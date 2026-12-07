"""In-memory stand-ins for the external adapters (no HTTP in tests)."""

from __future__ import annotations

from typing import Any


class FakeLLM:
    def __init__(self, response: dict[str, Any] | None = None) -> None:
        self.response = response
        self.calls: list[list[dict[str, Any]]] = []

    async def chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        self.calls.append(messages)
        return self.response

    async def aclose(self) -> None:
        pass


class FakeTranscription:
    def __init__(self, text: str = "") -> None:
        self.text = text

    async def transcribe(self, audio: bytes, mime_type: str) -> str:
        return self.text

    async def aclose(self) -> None:
        pass


class Outbox:
    """Collects everything the runtime sends over the WebSocket."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def __call__(self, payload: dict[str, Any]) -> None:
        self.sent.append(payload)
