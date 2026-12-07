"""
Per-session runtime: buffer + classifier loop + corrector loop + WS broadcaster.

PoC simplifications:
- One active session at a time (enforced at the WS layer).
- Two asyncio tasks: one running the classifier every `classifier_period_s`,
  one running the transcript corrector every `corrector_period_s`.
- DB is the source of truth for checklist state. Transcript stays in memory
  until the session ends, then is flushed to the session row.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session as OrmSession

import uuid

from app.adapters.llm import LLMAdapter
from app.adapters.transcription import TranscriptionAdapter
from app.core.config import settings
from app.core.db import SessionLocal
from app.models.checklist_item import ChecklistItem
from app.models.session import Session as SessionModel
from app.prompts import corrector as corrector_prompt
from app.prompts import extractor as extractor_prompt
from app.prompts.classifier import OpenItemForPrompt, build_messages
from app.schemas.checklist import ChecklistItemOut
from app.schemas.suggestion import SuggestionOut
from app.services.suggestions import Suggestion, SuggestionStore
from app.services.topic_classifier import (
    ClassifierRules,
    ItemSnapshot,
    ItemUpdate,
)
from app.services.transcript_buffer import TranscriptBuffer

log = logging.getLogger(__name__)

Sender = Callable[[dict[str, Any]], Awaitable[None]]


@contextmanager
def _db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class SessionRuntime:
    def __init__(
        self,
        session_id: str,
        transcription: TranscriptionAdapter,
        llm: LLMAdapter,
        send: Sender,
    ) -> None:
        self.session_id = session_id
        self.transcription = transcription
        self.llm = llm
        self.send = send
        self.buffer = TranscriptBuffer(window_seconds=settings.classifier_window_s)
        self.rules = ClassifierRules()
        self._last_classifier_words = 0
        self._last_corrector_words = 0
        self._last_extractor_words = 0
        self._classifier_task: asyncio.Task | None = None
        self._corrector_task: asyncio.Task | None = None
        self._extractor_task: asyncio.Task | None = None
        self.suggestions = SuggestionStore()
        self._stopped = asyncio.Event()

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        log.info("session %s runtime starting", self.session_id)
        await self._broadcast_checklist()
        await self._broadcast_transcript()
        await self.broadcast_suggestions()
        self._classifier_task = asyncio.create_task(self._classifier_loop())
        self._corrector_task = asyncio.create_task(self._corrector_loop())
        self._extractor_task = asyncio.create_task(self._extractor_loop())

    async def stop(self) -> None:
        log.info("session %s runtime stopping", self.session_id)
        self._stopped.set()
        for task in (
            self._classifier_task,
            self._corrector_task,
            self._extractor_task,
        ):
            if task is None:
                continue
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        with _db_session() as db:
            sess = db.get(SessionModel, self.session_id)
            if sess is not None:
                sess.transcript = self.buffer.display_text
                sess.ended_at = datetime.now(timezone.utc)
                db.commit()
        await self.transcription.aclose()
        await self.llm.aclose()

    # ------------------------------------------------------------------ audio

    async def ingest_audio(self, data: bytes, mime_type: str) -> None:
        if not data:
            return
        text = await self.transcription.transcribe(data, mime_type)
        await self.ingest_text(text)

    async def ingest_text(self, text: str) -> None:
        """Append already-transcribed text: Voxtral output, or phrases the
        browser recognised itself (Chrome Web Speech API)."""
        if not text or not text.strip():
            return
        before_words = self.buffer.total_words
        self.buffer.append(text)
        added = self.buffer.total_words - before_words
        await self._dev_log(
            "audio",
            f"chunk +{added} words (raw {len(text)} chars, deduped {len(text.split()) - added} dup words)",
        )
        await self._broadcast_transcript()

    # ------------------------------------------------------------------ classifier

    async def _classifier_loop(self) -> None:
        period = settings.classifier_period_s
        try:
            while not self._stopped.is_set():
                try:
                    await asyncio.wait_for(self._stopped.wait(), timeout=period)
                    return
                except asyncio.TimeoutError:
                    pass
                try:
                    await self._run_classifier_cycle()
                except Exception:
                    log.exception("classifier cycle failed")
        except asyncio.CancelledError:
            raise

    async def _run_classifier_cycle(self) -> None:
        new_words = self.buffer.new_words_since(self._last_classifier_words)
        if new_words < settings.classifier_min_new_words:
            await self._dev_log(
                "classifier",
                f"skip — only {new_words} new words since last run",
                level="debug",
            )
            return

        window = self.buffer.classifier_window_text()
        with _db_session() as db:
            items = self._snapshot_items(db)

        eligible = self.rules.eligible_items(items)
        if not eligible:
            updates = self.rules.apply_response(items, {"touched_items": []})
            if updates:
                await self._apply_and_broadcast(updates)
            self._last_classifier_words = self.buffer.total_words
            await self._dev_log(
                "classifier", "no open items eligible; ticked cooldowns"
            )
            return

        # Short aliases (i1, i2, ...) instead of UUIDs: small local models
        # copy them back far more reliably. Mapped back before the rules run.
        aliases = {f"i{n}": i.id for n, i in enumerate(eligible, start=1)}
        prompt_items = [
            OpenItemForPrompt(id=alias, title=i.title, description=i.description)
            for alias, i in zip(aliases, eligible)
        ]
        covered_titles = self.rules.already_covered_titles(items)
        messages = build_messages(prompt_items, covered_titles, window)

        await self._dev_log(
            "classifier",
            f"running: {len(eligible)} eligible, {len(covered_titles)} covered, "
            f"window={len(window)} chars, new_words={new_words}",
        )

        llm_response = await self.llm.chat_json(messages)
        if llm_response is None:
            await self._dev_log(
                "classifier", "LLM call failed or returned invalid JSON", level="warn"
            )
            self._last_classifier_words = self.buffer.total_words
            return

        touched = llm_response.get("touched_items") or []
        await self._dev_log(
            "classifier",
            f"LLM flagged {len(touched) if isinstance(touched, list) else 0} item(s)",
        )
        if isinstance(touched, list):
            for entry in touched:
                if isinstance(entry, dict) and entry.get("item_id") in aliases:
                    entry["item_id"] = aliases[entry["item_id"]]

        updates = self.rules.apply_response(items, llm_response)
        if updates:
            await self._apply_and_broadcast(updates)
            changed = [u for u in updates if u.state is not None]
            if changed:
                await self._dev_log(
                    "classifier",
                    "state changes: "
                    + ", ".join(f"{u.id[:8]}→{u.state.value}" for u in changed),
                )
        self._last_classifier_words = self.buffer.total_words

    def _snapshot_items(self, db: OrmSession) -> list[ItemSnapshot]:
        rows = (
            db.query(ChecklistItem)
            .filter(ChecklistItem.session_id == self.session_id)
            .all()
        )
        return [
            ItemSnapshot(
                id=r.id,
                title=r.title,
                description=r.description,
                state=r.state,
                cooldown_cycles=r.cooldown_cycles,
            )
            for r in rows
        ]

    async def _apply_and_broadcast(self, updates: list[ItemUpdate]) -> None:
        with _db_session() as db:
            for u in updates:
                row = db.get(ChecklistItem, u.id)
                if row is None:
                    continue
                if u.state is not None:
                    row.state = u.state
                if u.evidence is not None:
                    row.evidence = u.evidence
                if u.cooldown_cycles is not None:
                    row.cooldown_cycles = u.cooldown_cycles
            db.commit()
        await self._broadcast_checklist()

    async def _broadcast_checklist(self) -> None:
        with _db_session() as db:
            rows = (
                db.query(ChecklistItem)
                .filter(ChecklistItem.session_id == self.session_id)
                .order_by(ChecklistItem.order)
                .all()
            )
            payload = [
                ChecklistItemOut.model_validate(r).model_dump(mode="json") for r in rows
            ]
        await self.send({"type": "checklist_delta", "items": payload})

    async def _broadcast_transcript(self) -> None:
        await self.send({"type": "transcript_set", "text": self.buffer.display_text})

    # ------------------------------------------------------------------ corrector

    async def _corrector_loop(self) -> None:
        period = settings.corrector_period_s
        try:
            while not self._stopped.is_set():
                try:
                    await asyncio.wait_for(self._stopped.wait(), timeout=period)
                    return
                except asyncio.TimeoutError:
                    pass
                try:
                    await self._run_corrector_cycle()
                except Exception:
                    log.exception("corrector cycle failed")
        except asyncio.CancelledError:
            raise

    async def _run_corrector_cycle(self) -> None:
        new_words = self.buffer.new_words_since(self._last_corrector_words)
        if new_words < settings.corrector_min_new_words:
            return

        snapshot_raw = self.buffer.corrector_snapshot(settings.corrector_window_chars)
        if not snapshot_raw.strip():
            return

        await self._dev_log(
            "corrector",
            f"running on last {len(snapshot_raw)} chars ({new_words} new words)",
        )
        messages = corrector_prompt.build_messages(snapshot_raw)
        resp = await self.llm.chat_json(messages)
        if resp is None:
            await self._dev_log(
                "corrector", "LLM call failed/invalid JSON", level="warn"
            )
            self._last_corrector_words = self.buffer.total_words
            return

        cleaned = resp.get("cleaned")
        if not isinstance(cleaned, str) or not cleaned.strip():
            await self._dev_log(
                "corrector", "LLM returned no 'cleaned' field", level="warn"
            )
            self._last_corrector_words = self.buffer.total_words
            return

        # corrector_snapshot reads display_text, not raw — so the snapshot may
        # already contain a previous polish. We need to install the new
        # correction against the ACTUAL raw range that produced the snapshot.
        # Simplest: snapshot the raw tail of the same length and use that.
        raw_tail = self.buffer.raw_text[-len(snapshot_raw) :]
        applied = self.buffer.apply_correction(raw_tail, cleaned)
        if applied:
            await self._dev_log("corrector", f"applied: {len(cleaned)} cleaned chars")
            await self._broadcast_transcript()
        else:
            await self._dev_log(
                "corrector", "snapshot no longer present in raw (raced)", level="warn"
            )
        self._last_corrector_words = self.buffer.total_words

    # ------------------------------------------------------------------ extractor

    async def _extractor_loop(self) -> None:
        period = settings.extractor_period_s
        try:
            while not self._stopped.is_set():
                try:
                    await asyncio.wait_for(self._stopped.wait(), timeout=period)
                    return
                except asyncio.TimeoutError:
                    pass
                try:
                    await self._run_extractor_cycle()
                except Exception:
                    log.exception("extractor cycle failed")
        except asyncio.CancelledError:
            raise

    async def _run_extractor_cycle(self) -> None:
        new_words = self.buffer.new_words_since(self._last_extractor_words)
        if new_words < settings.extractor_min_new_words:
            return

        window = self.buffer.classifier_window_text(seconds=settings.extractor_window_s)
        with _db_session() as db:
            rows = (
                db.query(ChecklistItem)
                .filter(ChecklistItem.session_id == self.session_id)
                .all()
            )
            existing_titles = [r.title for r in rows]

        rejected = self.suggestions.rejected_norms()
        active = self.suggestions.list()
        active_payload = [
            {
                "id": s.id,
                "title": s.title,
                "description": s.description,
                "evidence": s.evidence,
            }
            for s in active
        ]
        await self._dev_log(
            "extractor",
            f"running: {len(existing_titles)} existing, "
            f"{len(active)} active, {len(rejected)} rejected, "
            f"window={len(window)} chars",
        )

        messages = extractor_prompt.build_messages(
            existing_titles, active_payload, rejected, window
        )
        resp = await self.llm.chat_json(messages)
        self._last_extractor_words = self.buffer.total_words
        if resp is None:
            await self._dev_log(
                "extractor", "LLM call failed/invalid JSON", level="warn"
            )
            return

        # Re-evaluation: drop obsolete suggestions the LLM flagged.
        obsolete_raw = resp.get("obsolete")
        expired = 0
        if isinstance(obsolete_raw, list):
            for sid in obsolete_raw:
                if isinstance(sid, str) and self.suggestions.expire(sid):
                    expired += 1

        # Parse + filter new suggestions.
        raw_new = resp.get("new")
        new_suggestions: list[Suggestion] = []
        low_conf_dropped = 0
        no_evidence_dropped = 0
        if isinstance(raw_new, list):
            for entry in raw_new:
                if not isinstance(entry, dict):
                    continue
                title = entry.get("title")
                if not isinstance(title, str) or not title.strip():
                    continue
                conf = entry.get("confidence")
                if conf not in ("high", "medium"):
                    # "low" or malformed → drop.
                    low_conf_dropped += 1
                    continue
                ev = entry.get("evidence")
                if not isinstance(ev, str) or not ev.strip():
                    no_evidence_dropped += 1
                    continue
                desc = entry.get("description")
                rationale = entry.get("rationale") or ""
                new_suggestions.append(
                    Suggestion(
                        id=str(uuid.uuid4()),
                        title=title.strip(),
                        description=desc
                        if isinstance(desc, str) and desc.strip()
                        else None,
                        rationale=rationale if isinstance(rationale, str) else "",
                        evidence=ev.strip(),
                        confidence=conf,
                    )
                )

        added = self.suggestions.merge(new_suggestions, existing_titles)

        dropped_notes: list[str] = []
        if low_conf_dropped:
            dropped_notes.append(f"{low_conf_dropped} low/unknown confidence")
        if no_evidence_dropped:
            dropped_notes.append(f"{no_evidence_dropped} missing evidence")
        dropped_str = f" (dropped {', '.join(dropped_notes)})" if dropped_notes else ""

        await self._dev_log(
            "extractor",
            f"-{expired} obsolete, +{added} new{dropped_str}; "
            f"total active: {len(self.suggestions.list())}",
        )
        if expired or added:
            await self.broadcast_suggestions()

    async def broadcast_suggestions(self) -> None:
        items = [
            SuggestionOut(
                id=s.id,
                title=s.title,
                description=s.description,
                rationale=s.rationale,
                evidence=s.evidence,
                confidence=s.confidence,
            ).model_dump(mode="json")
            for s in self.suggestions.list()
        ]
        await self.send({"type": "suggestions_set", "suggestions": items})

    # ------------------------------------------------------------------ dev log

    async def _dev_log(self, source: str, message: str, level: str = "info") -> None:
        log_fn = getattr(log, level if level != "warn" else "warning", log.info)
        log_fn("[%s] %s", source, message)
        if settings.dev_log_to_ws:
            await self.send(
                {
                    "type": "log",
                    "source": source,
                    "level": level,
                    "message": message,
                }
            )
