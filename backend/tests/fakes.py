"""In-memory stand-ins for the external adapters (no HTTP in tests)."""

from __future__ import annotations

import asyncio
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


class GatedLLM:
    """An LLM call that blocks until released, then returns ``response``."""

    def __init__(self, response: dict[str, Any] | None) -> None:
        self.response = response
        self.called = asyncio.Event()
        self.gate = asyncio.Event()

    async def chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        self.called.set()
        await self.gate.wait()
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


class GatedTranscription:
    """Transcription that blocks until released, recording what it was given."""

    def __init__(self) -> None:
        self.gate = asyncio.Event()
        self.started: list[bytes] = []

    async def transcribe(self, audio: bytes, mime_type: str) -> str:
        self.started.append(audio)
        await self.gate.wait()
        return audio.decode()

    async def aclose(self) -> None:
        pass


class HangingLLM:
    """An LLM call that never returns (until cancelled)."""

    def __init__(self) -> None:
        self.called = asyncio.Event()

    async def chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        self.called.set()
        await asyncio.Event().wait()
        return None

    async def aclose(self) -> None:
        pass


class ScriptedLLM:
    """Returns ``responses`` one per call, in order (``None`` once exhausted)."""

    def __init__(self, responses: list[dict[str, Any] | None]) -> None:
        self.responses = list(responses)
        self.calls: list[list[dict[str, Any]]] = []

    async def chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        self.calls.append(messages)
        return self.responses.pop(0) if self.responses else None

    async def aclose(self) -> None:
        pass
