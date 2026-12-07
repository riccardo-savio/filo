import logging
from typing import Protocol

import httpx

from app.core.config import settings

log = logging.getLogger(__name__)


class TranscriptionAdapter(Protocol):
    async def transcribe(self, audio: bytes, mime_type: str) -> str: ...
    async def aclose(self) -> None: ...


class OpenAITranscriptionAdapter:
    """
    OpenAI-compatible transcription client (default model: Voxtral Mini 3B).

    The base URL is expected to include the API version prefix
    (e.g. ``https://api.openai.com/v1``), matching the convention used by
    the official OpenAI SDK. This adapter only appends the endpoint name,
    so `POST {base_url}/audio/transcriptions` with multipart form:
      - file: the audio payload
      - model: model name
      - language: "it"
      - response_format: "json" (OpenAI default)

    Response: { "text": "..." } per OpenAI's Whisper contract. All HTTP is
    isolated here, so a server with a different contract only touches this file.
    """

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self._base_url = (base_url or settings.transcription_api_url).rstrip("/")
        self._model = model or settings.transcription_model
        headers: dict[str, str] = {}
        key = api_key or settings.transcription_api_key
        if key:
            headers["Authorization"] = f"Bearer {key}"
        self._client = httpx.AsyncClient(
            base_url=self._base_url, headers=headers, timeout=timeout
        )

    async def transcribe(self, audio: bytes, mime_type: str = "audio/webm") -> str:
        files = {"file": ("chunk.webm", audio, mime_type)}
        data = {
            "model": self._model,
            "language": "it",
            "response_format": "json",
        }
        try:
            resp = await self._client.post(
                "/audio/transcriptions", files=files, data=data
            )
        except httpx.RequestError as e:
            log.warning("transcription request failed: %s", e)
            return ""
        if resp.status_code >= 400:
            # Surface the server's error body — OpenAI-compatible gateways
            # encode the actual reason (wrong schema, unsupported model,
            # invalid audio) here, not in the HTTP status line.
            log.warning("transcription HTTP %s: %s", resp.status_code, resp.text[:500])
            return ""
        try:
            payload = resp.json()
            return (payload.get("text") or "").strip()
        except ValueError:
            # Some OpenAI-compatible servers return text/plain with response_format=text
            return resp.text.strip()

    async def aclose(self) -> None:
        await self._client.aclose()
