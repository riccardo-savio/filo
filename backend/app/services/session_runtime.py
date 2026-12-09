"""
Per-session runtime: transcript buffer, background loops and WS broadcaster.

PoC simplifications:
- One active session at a time (enforced at the WS layer).
- Five asyncio tasks: an audio worker draining the bounded clip queue into
  the transcription adapter, and four periodic loops, the classifier
  (`classifier_period_s`), the transcript corrector (`corrector_period_s`),
  the topic extractor (`extractor_period_s`) and the notes writer
  (`notes_period_s`).
- DB is the source of truth for checklist state. Transcript stays in memory
  while the session is live and is flushed to the session row when the runtime
  stops (a disconnect only pauses: the next connection reloads it).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from app.adapters.llm import LLMAdapter
from app.adapters.transcription import TranscriptionAdapter
from app.core.config import settings
from app.prompts import corrector as corrector_prompt
from app.prompts import extractor as extractor_prompt
from app.prompts import notes as notes_prompt
from app.prompts.classifier import OpenItemForPrompt, build_messages
from app.schemas.llm import parse_corrector, parse_extractor, parse_notes
from app.services import notes_store
from app.services.checklist_store import (
    load_serialized,
    load_snapshot,
    load_transcript,
    pause_session,
    save_updates,
)
from app.services.suggestions import Suggestion, SuggestionStore
from app.services.topic_classifier import (
    ClassifierRules,
    ItemUpdate,
)
from app.services.transcript_buffer import TranscriptBuffer

log = logging.getLogger(__name__)

Sender = Callable[[dict[str, Any]], Awaitable[None]]

# Audio clips waiting for transcription. The browser sends a 10 s clip every
# 8 s (2 s overlap); if transcription falls this far behind, stale audio is
# worth less than keeping up, so the oldest clip is dropped.
AUDIO_QUEUE_MAX = 8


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
        self._last_notes_words = 0
        self._classifier_task: asyncio.Task[None] | None = None
        self._corrector_task: asyncio.Task[None] | None = None
        self._extractor_task: asyncio.Task[None] | None = None
        self._notes_task: asyncio.Task[None] | None = None
        self._audio_task: asyncio.Task[None] | None = None
        self._audio_queue: asyncio.Queue[tuple[bytes, str]] = asyncio.Queue(
            maxsize=AUDIO_QUEUE_MAX
        )
        self.suggestions = SuggestionStore()
        self._stopped = asyncio.Event()
        self._stop_lock = asyncio.Lock()
        self._stop_done = False
        # True once the saved transcript has been preloaded; until then the
        # buffer must not be persisted (it would wipe the saved text).
        self._loaded = False

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()

    async def wait_stopped(self) -> None:
        await self._stopped.wait()

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        log.info("session %s runtime starting", self.session_id)
        saved = await asyncio.to_thread(load_transcript, self.session_id)
        if saved.strip():
            # Resuming: the saved text is history, not new speech, so it must
            # not trigger any periodic cycle by itself.
            self.buffer.append(saved, now=time.monotonic() - self._history_age())
            total = self.buffer.total_words
            self._last_classifier_words = total
            self._last_corrector_words = total
            self._last_extractor_words = total
            self._last_notes_words = total
        self._loaded = True
        await self.broadcast_checklist()
        await self._broadcast_transcript()
        await self.broadcast_suggestions()
        await self.broadcast_notes()
        if self._stopped.is_set():
            # stop() ran while we were starting (e.g. POST /end): start no tasks.
            return
        self._audio_task = asyncio.create_task(self._audio_worker())
        self._classifier_task = asyncio.create_task(
            self._periodic(
                "classifier", settings.classifier_period_s, self._run_classifier_cycle
            )
        )
        self._corrector_task = asyncio.create_task(
            self._periodic(
                "corrector", settings.corrector_period_s, self._run_corrector_cycle
            )
        )
        self._extractor_task = asyncio.create_task(
            self._periodic(
                "extractor", settings.extractor_period_s, self._run_extractor_cycle
            )
        )
        self._notes_task = asyncio.create_task(
            self._periodic("notes", settings.notes_period_s, self._run_notes_cycle)
        )

    def _history_age(self) -> float:
        """Age that puts preloaded history outside every LLM window.

        Extend the max() when a cycle gains its own window setting.
        """
        return (
            max(
                self.buffer.window_seconds,
                settings.extractor_window_s,
                settings.notes_window_s,
            )
            + 1
        )

    async def stop(self) -> None:
        """Pause the session: stop the loops and save the transcript.

        Idempotent: concurrent or repeated calls all wait for the one shutdown.
        """
        async with self._stop_lock:
            if self._stop_done:
                return
            log.info("session %s runtime stopping", self.session_id)
            self._stopped.set()
            for task in (
                self._audio_task,
                self._classifier_task,
                self._corrector_task,
                self._extractor_task,
                self._notes_task,
            ):
                if task is None:
                    continue
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            if self._loaded:
                await asyncio.to_thread(
                    pause_session, self.session_id, self.buffer.display_text
                )
            await self.transcription.aclose()
            await self.llm.aclose()
            self._stop_done = True

    async def _periodic(
        self, name: str, period: float, cycle: Callable[[], Awaitable[None]]
    ) -> None:
        """Run ``cycle`` every ``period`` seconds until the runtime stops.

        A failing cycle is logged and the loop carries on: one bad LLM call
        must not end the session's tracking.
        """
        while not self._stopped.is_set():
            try:
                await asyncio.wait_for(self._stopped.wait(), timeout=period)
                return
            except TimeoutError:
                pass
            try:
                await cycle()
            except Exception:
                log.exception("%s cycle failed", name)

    # ------------------------------------------------------------------ audio

    def enqueue_audio(self, data: bytes, mime_type: str) -> None:
        """Queue a clip for transcription without waiting for it."""
        if not data:
            return
        if self._audio_queue.full():
            self._audio_queue.get_nowait()
            log.warning("transcription is falling behind: dropped oldest clip")
        self._audio_queue.put_nowait((data, mime_type))

    async def _audio_worker(self) -> None:
        """Transcribe queued clips one at a time, in arrival order."""
        while True:
            data, mime_type = await self._audio_queue.get()
            try:
                text = await self.transcription.transcribe(data, mime_type)
                await self.ingest_text(text)
            except Exception:
                log.exception("audio clip transcription failed")

    async def ingest_text(self, text: str) -> None:
        """Append already-transcribed text: transcription output, or phrases the
        browser recognised itself (Chrome Web Speech API)."""
        if not text or not text.strip():
            return
        before_words = self.buffer.total_words
        self.buffer.append(text)
        added = self.buffer.total_words - before_words
        await self._dev_log(
            "audio",
            f"chunk +{added} words (raw {len(text)} chars, "
            f"deduped {len(text.split()) - added} dup words)",
        )
        await self._broadcast_transcript()

    # ------------------------------------------------------------------ classifier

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
        items = await asyncio.to_thread(load_snapshot, self.session_id)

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
            for alias, i in zip(aliases, eligible, strict=True)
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
            changes = [f"{u.id[:8]}→{u.state.value}" for u in updates if u.state]
            if changes:
                await self._dev_log(
                    "classifier", "state changes: " + ", ".join(changes)
                )
        self._last_classifier_words = self.buffer.total_words

    async def _apply_and_broadcast(self, updates: list[ItemUpdate]) -> None:
        await asyncio.to_thread(save_updates, updates)
        await self.broadcast_checklist()

    async def broadcast_checklist(self) -> None:
        payload = await asyncio.to_thread(load_serialized, self.session_id)
        await self.send({"type": "checklist_delta", "items": payload})

    async def _broadcast_transcript(self) -> None:
        await self.send({"type": "transcript_set", "text": self.buffer.display_text})

    # ------------------------------------------------------------------ corrector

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
        parsed = parse_corrector(await self.llm.chat_json(messages))
        if parsed is None:
            await self._dev_log(
                "corrector",
                "LLM call failed or returned no 'cleaned' text",
                level="warn",
            )
            self._last_corrector_words = self.buffer.total_words
            return
        cleaned = parsed.cleaned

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

    async def _run_extractor_cycle(self) -> None:
        new_words = self.buffer.new_words_since(self._last_extractor_words)
        if new_words < settings.extractor_min_new_words:
            return

        window = self.buffer.classifier_window_text(seconds=settings.extractor_window_s)
        snapshot = await asyncio.to_thread(load_snapshot, self.session_id)
        existing_titles = [i.title for i in snapshot]

        rejected = self.suggestions.rejected_norms()
        active = self.suggestions.active()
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
        result = parse_extractor(await self.llm.chat_json(messages))
        self._last_extractor_words = self.buffer.total_words
        if result is None:
            await self._dev_log(
                "extractor", "LLM call failed/invalid JSON", level="warn"
            )
            return
        response, drops = result

        # Re-evaluation: drop obsolete suggestions the LLM flagged.
        expired = sum(1 for sid in response.obsolete if self.suggestions.expire(sid))

        new_suggestions = [
            Suggestion(
                id=str(uuid.uuid4()),
                title=n.title,
                description=n.description,
                rationale=n.rationale,
                evidence=n.evidence,
                confidence="high" if n.confidence == "high" else "medium",
            )
            for n in response.new
        ]
        added = self.suggestions.merge(new_suggestions, existing_titles)

        dropped_notes: list[str] = []
        if drops.low_confidence:
            dropped_notes.append(f"{drops.low_confidence} low confidence")
        if drops.invalid:
            dropped_notes.append(f"{drops.invalid} malformed (e.g. no evidence)")
        dropped_str = f" (dropped {', '.join(dropped_notes)})" if dropped_notes else ""

        await self._dev_log(
            "extractor",
            f"-{expired} obsolete, +{added} new{dropped_str}; "
            f"total active: {len(self.suggestions.active())}",
        )
        if expired or added:
            await self.broadcast_suggestions()

    # ------------------------------------------------------------------ notes

    async def _run_notes_cycle(self) -> None:
        new_words = self.buffer.new_words_since(self._last_notes_words)
        if new_words < settings.notes_min_new_words:
            return

        window = self.buffer.classifier_window_text(seconds=settings.notes_window_s)
        state = await asyncio.to_thread(notes_store.load_state, self.session_id)
        aliases = notes_prompt.make_aliases(state)
        await self._dev_log(
            "notes",
            f"running: {len(state.sections)} sections, "
            f"{sum(1 for b in state.blocks if not b.deleted)} lines, "
            f"{sum(1 for b in state.blocks if b.deleted)} removed, "
            f"window={len(window)} chars",
        )

        messages = notes_prompt.build_messages(state, aliases, window)
        ops = parse_notes(await self.llm.chat_json(messages))
        self._last_notes_words = self.buffer.total_words
        if ops is None:
            await self._dev_log("notes", "LLM call failed/invalid JSON", level="warn")
            return

        # Re-resolved against the stored state: user edits made during the
        # LLM call win over this (older) snapshot.
        changes = await asyncio.to_thread(
            notes_store.apply_llm_ops, self.session_id, ops, aliases
        )
        dropped = (
            f" (dropped {len(changes.dropped)}: {'; '.join(changes.dropped)})"
            if changes.dropped
            else ""
        )
        await self._dev_log(
            "notes",
            f"+{len(changes.new_sections)} sections, +{len(changes.new_blocks)} "
            f"lines, ~{len(changes.updates)} updated, -{len(changes.removals)} "
            f"removed{dropped}",
        )
        if not changes.empty():
            await self.broadcast_notes()

    async def broadcast_suggestions(self) -> None:
        items = [s.to_out().model_dump(mode="json") for s in self.suggestions.active()]
        await self.send({"type": "suggestions_set", "suggestions": items})

    async def broadcast_notes(self) -> None:
        payload = await asyncio.to_thread(notes_store.load_serialized, self.session_id)
        await self.send({"type": "notes_set", "sections": payload})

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
