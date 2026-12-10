"""Session lifecycle: disconnect pauses, reconnect resumes, /end is final."""

import asyncio
import threading
import time
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from app.core.config import settings
from app.models.session import Session as SessionModel
from app.services import checklist_store, session_runtime
from app.services.session_manager import manager
from app.services.session_runtime import SessionRuntime
from tests.fakes import FakeLLM, FakeTranscription, Outbox


class CountingLLM(FakeLLM):
    def __init__(self) -> None:
        super().__init__()
        self.closed = 0

    async def aclose(self) -> None:
        self.closed += 1


def _runtime(session_id: str, llm: FakeLLM, out: Outbox) -> SessionRuntime:
    return SessionRuntime(
        session_id=session_id,
        transcription=FakeTranscription(),
        llm=llm,
        send=out,
    )


async def test_runtime_stop_pauses_without_ending(
    db: Session, session_with_items: Callable[[int], str]
) -> None:
    session_id = session_with_items(1)
    runtime = _runtime(session_id, FakeLLM(), Outbox())
    await runtime.start()
    await runtime.ingest_text("ciao a tutti")

    await runtime.stop()

    row = db.get(SessionModel, session_id)
    assert row is not None
    db.refresh(row)
    assert row.ended_at is None
    assert row.transcript == "ciao a tutti"


async def test_stop_is_idempotent(session_id: str) -> None:
    llm = CountingLLM()
    runtime = _runtime(session_id, llm, Outbox())
    await runtime.start()

    await asyncio.gather(runtime.stop(), runtime.stop())
    await runtime.stop()

    assert runtime.stopped
    assert llm.closed == 1


async def test_resume_preloads_transcript_without_triggering_cycles(
    db: Session,
    session_with_items: Callable[[int], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "classifier_period_s", 0.01)
    monkeypatch.setattr(settings, "classifier_min_new_words", 1)
    session_id = session_with_items(1)
    saved = "parola " * 50
    row = db.get(SessionModel, session_id)
    assert row is not None
    row.transcript = saved
    db.commit()
    llm = FakeLLM()
    out = Outbox()
    runtime = _runtime(session_id, llm, out)

    await runtime.start()
    await asyncio.sleep(0.05)
    await runtime.stop()

    assert llm.calls == []
    first = next(m for m in out.sent if m["type"] == "transcript_set")
    assert first["text"] == saved.strip()


def _create(client: TestClient) -> str:
    return client.post(
        "/api/sessions", json={"title": "Call", "items": [{"title": "Intro"}]}
    ).json()["id"]


def test_ws_reconnect_after_disconnect_is_accepted(client: TestClient) -> None:
    session_id = _create(client)
    with client.websocket_connect(f"/ws/sessions/{session_id}") as ws:
        for _ in range(4):
            ws.receive_json()
        ws.send_json({"type": "transcript_text", "text": "Buongiorno a tutti"})
        assert ws.receive_json()["type"] == "transcript_set"

    # The server-side cleanup of the first socket runs asynchronously.
    deadline = time.monotonic() + 2
    while manager.current() is not None and time.monotonic() < deadline:
        time.sleep(0.01)

    with client.websocket_connect(f"/ws/sessions/{session_id}") as ws:
        events = [ws.receive_json() for _ in range(4)]

    transcript = next(e for e in events if e["type"] == "transcript_set")
    assert "Buongiorno a tutti" in transcript["text"]


def test_end_stops_live_runtime_and_closes_socket(client: TestClient) -> None:
    session_id = _create(client)
    with client.websocket_connect(f"/ws/sessions/{session_id}") as ws:
        for _ in range(4):
            ws.receive_json()

        first = client.post(f"/api/sessions/{session_id}/end")
        assert first.status_code == 200
        ended_at = first.json()["ended_at"]
        assert ended_at is not None

        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 4005

    second = client.post(f"/api/sessions/{session_id}/end")
    assert second.status_code == 200
    assert second.json()["ended_at"] == ended_at


def test_shutdown_pauses_live_session(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api import ws as ws_module
    from app.main import app

    original = ws_module._pause_and_detach

    async def slow_pause_and_detach(runtime: SessionRuntime) -> None:
        # Keep the handler's own cleanup pending when the app shuts down.
        await asyncio.sleep(0.3)
        await original(runtime)

    monkeypatch.setattr(ws_module, "_pause_and_detach", slow_pause_and_detach)

    with TestClient(app) as c:
        session_id = _create(c)
        with c.websocket_connect(f"/ws/sessions/{session_id}") as ws:
            for _ in range(4):
                ws.receive_json()
            ws.send_json({"type": "transcript_text", "text": "Buongiorno a tutti"})
            assert ws.receive_json()["type"] == "transcript_set"
        # Leaving the app context now races the slow handler cleanup.
    row = db.get(SessionModel, session_id)
    assert row is not None
    db.refresh(row)
    assert row.ended_at is None
    assert "Buongiorno a tutti" in row.transcript
    assert manager.current() is None


def test_end_unknown_session_is_404(client: TestClient) -> None:
    assert client.post("/api/sessions/nope/end").status_code == 404


def test_ended_session_refuses_ws_with_4005(client: TestClient) -> None:
    session_id = _create(client)
    client.post(f"/api/sessions/{session_id}/end")

    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect(f"/ws/sessions/{session_id}") as ws,
    ):
        ws.receive_json()

    assert exc.value.code == 4005


async def test_resumed_history_is_outside_the_llm_windows(
    db: Session,
    session_with_items: Callable[[int], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "classifier_period_s", 0.01)
    monkeypatch.setattr(settings, "classifier_min_new_words", 1)
    session_id = session_with_items(1)
    row = db.get(SessionModel, session_id)
    assert row is not None
    row.transcript = "vecchia storia del progetto"
    db.commit()
    llm = FakeLLM()
    runtime = _runtime(session_id, llm, Outbox())

    await runtime.start()
    await runtime.ingest_text("budget nuovo")
    await asyncio.sleep(0.1)
    await runtime.stop()

    assert llm.calls
    user_message = llm.calls[0][-1]["content"]
    assert "budget nuovo" in user_message
    assert "vecchia storia" not in user_message
    assert runtime.buffer.display_text == "vecchia storia del progetto budget nuovo"


async def test_stop_during_start_keeps_saved_transcript_and_starts_nothing(
    db: Session,
    session_with_items: Callable[[int], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_id = session_with_items(1)
    row = db.get(SessionModel, session_id)
    assert row is not None
    row.transcript = "testo salvato"
    db.commit()

    gate = threading.Event()
    real_load = checklist_store.load_transcript

    def slow_load(sid: str) -> str:
        gate.wait(2)
        return real_load(sid)

    monkeypatch.setattr(session_runtime, "load_transcript", slow_load)
    runtime = _runtime(session_id, FakeLLM(), Outbox())

    starting = asyncio.create_task(runtime.start())
    await asyncio.sleep(0.02)
    stopping = asyncio.create_task(runtime.stop())
    await asyncio.sleep(0.02)
    gate.set()
    await asyncio.gather(starting, stopping)

    db.refresh(row)
    assert row.transcript == "testo salvato"
    assert runtime._audio_task is None
    assert runtime._classifier_task is None
