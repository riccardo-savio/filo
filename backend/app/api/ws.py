import asyncio
import json
import logging
from typing import Any, Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.adapters.factory import make_llm_adapter
from app.adapters.transcription import OpenAITranscriptionAdapter
from app.core.db import SessionLocal
from app.models.session import Session as SessionModel
from app.services.session_manager import manager
from app.services.session_runtime import SessionRuntime

router = APIRouter()
log = logging.getLogger(__name__)


def _session_status(session_id: str) -> Literal["missing", "ended", "live"]:
    with SessionLocal() as db:
        sess = db.get(SessionModel, session_id)
        if sess is None:
            return "missing"
        return "ended" if sess.ended_at is not None else "live"


async def _pause_and_detach(runtime: SessionRuntime) -> None:
    await runtime.stop()
    await manager.detach(runtime)


@router.websocket("/ws/sessions/{session_id}")
async def session_ws(websocket: WebSocket, session_id: str) -> None:
    # Reject unknown or finished sessions up front.
    status = await asyncio.to_thread(_session_status, session_id)
    if status == "missing":
        await websocket.close(code=4004, reason="session not found")
        return
    if status == "ended":
        await websocket.close(code=4005, reason="session already ended")
        return

    await websocket.accept()

    async def send(payload: dict[str, Any]) -> None:
        try:
            await websocket.send_json(payload)
        except Exception:
            log.warning("ws send failed", exc_info=True)

    runtime = SessionRuntime(
        session_id=session_id,
        transcription=OpenAITranscriptionAdapter(),
        llm=make_llm_adapter(),
        send=send,
    )

    attached = await manager.attach(runtime)
    if not attached:
        await websocket.send_json(
            {"type": "error", "message": "another session is active"}
        )
        await websocket.close(code=4001, reason="another session is active")
        return

    await runtime.start()

    try:
        while True:
            receive = asyncio.ensure_future(websocket.receive())
            stopped = asyncio.ensure_future(runtime.wait_stopped())
            await asyncio.wait({receive, stopped}, return_when=asyncio.FIRST_COMPLETED)
            if not receive.done():
                # The runtime was stopped by POST /end: close the socket.
                receive.cancel()
                stopped.cancel()
                await websocket.close(code=4005, reason="session ended")
                break
            stopped.cancel()
            msg = receive.result()
            msg_type = msg.get("type")
            if msg_type == "websocket.disconnect":
                break
            # Binary frames are audio clips to transcribe. Text frames are JSON
            # messages; `transcript_text` carries a phrase already recognised
            # by the browser (Chrome Web Speech API), so transcription is skipped.
            if (payload := msg.get("bytes")) is not None:
                runtime.enqueue_audio(payload, "audio/webm")
            elif (raw := msg.get("text")) is not None:
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    log.warning("ignoring non-JSON text frame")
                    continue
                if (
                    isinstance(data, dict)
                    and data.get("type") == "transcript_text"
                    and isinstance(data.get("text"), str)
                ):
                    await runtime.ingest_text(data["text"])
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("ws loop crashed")
    finally:
        # Shielded so a cancelled handler still saves the transcript and frees
        # the singleton slot for the next connection.
        await asyncio.shield(_pause_and_detach(runtime))
