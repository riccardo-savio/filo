"""SessionRuntime notes cycle: LLM ops are applied, broadcast and ownership-safe."""

import asyncio
import uuid
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.note import Author, NoteBlock, NoteSection
from app.schemas.notes import BlockPatch
from app.services import notes_store
from app.services.session_runtime import SessionRuntime
from tests.fakes import FakeLLM, FakeTranscription, GatedLLM, Outbox


def _runtime(session_id: str, llm: Any, outbox: Outbox) -> SessionRuntime:
    return SessionRuntime(
        session_id=session_id,
        transcription=FakeTranscription(),
        llm=llm,
        send=outbox,
    )


async def _until(predicate: Any, timeout: float = 2.0) -> None:
    async def poll() -> None:
        while not predicate():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), timeout)


def _fast(monkeypatch: pytest.MonkeyPatch, min_new_words: int = 1) -> None:
    monkeypatch.setattr(settings, "notes_period_s", 0.01)
    monkeypatch.setattr(settings, "notes_min_new_words", min_new_words)
    # Keep the other LLM cycles out of these tests.
    for name in ("classifier", "corrector", "extractor"):
        monkeypatch.setattr(settings, f"{name}_min_new_words", 10_000)
    monkeypatch.setattr(settings, "dev_log_to_ws", True)


def _notes_sets(outbox: Outbox) -> list[dict[str, Any]]:
    return [m for m in outbox.sent if m["type"] == "notes_set"]


async def test_notes_cycle_applies_ops_and_broadcasts(
    session_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fast(monkeypatch)
    outbox = Outbox()
    llm = FakeLLM(
        {
            "ops": [
                {"op": "add_section", "ref": "n1", "title": "Tempi"},
                {"op": "add_block", "section": "n1", "text": "Go-live a marzo"},
            ]
        }
    )
    runtime = _runtime(session_id, llm, outbox)
    await runtime.start()
    try:
        await runtime.ingest_text("il go-live è previsto a marzo")

        def done() -> bool:
            sets = _notes_sets(outbox)
            if not sets:
                return False
            sections = sets[-1]["sections"]
            return len(sections) == 1 and len(sections[0]["blocks"]) == 1

        await _until(done)
    finally:
        await runtime.stop()

    block = _notes_sets(outbox)[-1]["sections"][0]["blocks"][0]
    assert block["text"] == "Go-live a marzo"
    assert block["author"] == "llm"


async def test_notes_cycle_skips_below_min_new_words(
    session_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fast(monkeypatch, min_new_words=1000)
    llm = FakeLLM({"ops": []})
    runtime = _runtime(session_id, llm, Outbox())
    await runtime.start()
    try:
        await runtime.ingest_text("poche parole")
        await asyncio.sleep(0.05)
    finally:
        await runtime.stop()

    assert llm.calls == []


async def test_user_edit_during_inflight_call_wins(
    session_id: str, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fast(monkeypatch)
    section_id, block_id = str(uuid.uuid4()), str(uuid.uuid4())
    db.add(
        NoteSection(
            id=section_id,
            session_id=session_id,
            title="Tempi",
            order=0,
            author=Author.LLM,
        )
    )
    db.flush()
    db.add(
        NoteBlock(
            id=block_id,
            session_id=session_id,
            section_id=section_id,
            text="Go-live a marzo",
            order=0,
            author=Author.LLM,
            deleted=False,
        )
    )
    db.commit()

    llm = GatedLLM({"ops": [{"op": "update_block", "block": "b1", "text": "LLM"}]})
    outbox = Outbox()
    runtime = _runtime(session_id, llm, outbox)
    await runtime.start()
    try:
        await runtime.ingest_text("il go-live slitta ad aprile")
        await asyncio.wait_for(llm.called.wait(), 2)

        await asyncio.to_thread(
            notes_store.patch_block, block_id, BlockPatch(text="mio")
        )
        llm.gate.set()
        # Positive evidence that apply_llm_ops ran and rejected the op.
        await _until(
            lambda: any(
                m["type"] == "log"
                and m["source"] == "notes"
                and "dropped 1" in m["message"]
                for m in outbox.sent
            )
        )
    finally:
        await runtime.stop()

    db.expire_all()
    block = db.scalars(select(NoteBlock).where(NoteBlock.id == block_id)).one()
    assert block.text == "mio"
    assert block.author == Author.USER
