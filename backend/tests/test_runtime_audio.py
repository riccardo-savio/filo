"""Audio ingestion: the WebSocket receive loop must never wait on transcription."""

import asyncio
from collections.abc import AsyncIterator, Callable

import pytest
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.session import Session as SessionModel
from app.services.session_runtime import AUDIO_QUEUE_MAX, SessionRuntime
from tests.fakes import FakeLLM, GatedTranscription, HangingLLM, Outbox


async def _until(condition: Callable[[], bool], timeout: float = 1.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.001)


Gated = tuple[SessionRuntime, GatedTranscription]


@pytest.fixture
async def gated(session_id: str) -> AsyncIterator[Gated]:
    transcription = GatedTranscription()
    runtime = SessionRuntime(
        session_id=session_id,
        transcription=transcription,
        llm=FakeLLM(),
        send=Outbox(),
    )
    await runtime.start()
    yield runtime, transcription
    transcription.gate.set()
    await runtime.stop()


async def test_enqueue_does_not_wait_for_transcription(gated: Gated) -> None:
    runtime, transcription = gated

    for n in range(3):
        runtime.enqueue_audio(f"clip{n}".encode(), "audio/webm")

    # Returned immediately even though transcription is blocked.
    await _until(lambda: transcription.started == [b"clip0"])


async def test_full_queue_drops_oldest(gated: Gated) -> None:
    runtime, transcription = gated
    runtime.enqueue_audio(b"clip0", "audio/webm")
    await _until(lambda: transcription.started == [b"clip0"])

    for n in range(1, AUDIO_QUEUE_MAX + 2):
        runtime.enqueue_audio(f"clip{n}".encode(), "audio/webm")
    transcription.gate.set()

    expected = [b"clip0"] + [f"clip{n}".encode() for n in range(2, AUDIO_QUEUE_MAX + 2)]
    await _until(lambda: len(transcription.started) == len(expected))
    assert transcription.started == expected


async def test_clips_are_transcribed_in_order(gated: Gated) -> None:
    runtime, transcription = gated
    transcription.gate.set()

    for n in range(4):
        runtime.enqueue_audio(f"clip{n}".encode(), "audio/webm")

    await _until(lambda: len(transcription.started) == 4)
    assert transcription.started == [b"clip0", b"clip1", b"clip2", b"clip3"]
    await _until(lambda: runtime.buffer.display_text == "clip0 clip1 clip2 clip3")


async def test_stop_during_inflight_llm_call_pauses_and_persists_transcript(
    db: Session,
    session_with_items: Callable[[int], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "classifier_period_s", 0.01)
    monkeypatch.setattr(settings, "classifier_min_new_words", 1)
    session_id = session_with_items(1)
    llm = HangingLLM()
    runtime = SessionRuntime(
        session_id=session_id,
        transcription=GatedTranscription(),
        llm=llm,
        send=Outbox(),
    )
    await runtime.start()
    await runtime.ingest_text("parliamo del budget")
    await asyncio.wait_for(llm.called.wait(), 1)

    await asyncio.wait_for(runtime.stop(), 1)

    row = db.get(SessionModel, session_id)
    assert row is not None
    db.refresh(row)
    assert row.ended_at is None
    assert row.transcript == "parliamo del budget"
