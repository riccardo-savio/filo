"""WebSocket endpoint: session checks and the browser-transcribed text path."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


def test_unknown_session_is_closed_with_4004(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect("/ws/sessions/nope") as ws,
    ):
        ws.receive_json()

    assert exc.value.code == 4004


def test_text_frames_reach_the_transcript_and_junk_is_ignored(
    client: TestClient,
) -> None:
    session_id = client.post(
        "/api/sessions", json={"title": "Call", "items": [{"title": "Intro"}]}
    ).json()["id"]

    with client.websocket_connect(f"/ws/sessions/{session_id}") as ws:
        # Initial state: checklist, transcript, suggestions, notes.
        initial = {ws.receive_json()["type"] for _ in range(4)}
        assert initial == {
            "checklist_delta",
            "transcript_set",
            "suggestions_set",
            "notes_set",
        }

        ws.send_text("not json")
        ws.send_json({"type": "transcript_text", "text": "Buongiorno a tutti"})

        msg = ws.receive_json()
        assert msg == {"type": "transcript_set", "text": "Buongiorno a tutti"}
