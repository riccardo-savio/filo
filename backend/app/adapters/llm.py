import json
import logging
from typing import Any, Protocol

import httpx

from app.core.config import settings

log = logging.getLogger(__name__)


class LLMAdapter(Protocol):
    async def chat_json(
        self, messages: list[dict[str, Any]]
    ) -> dict[str, Any] | None: ...
    async def aclose(self) -> None: ...


class OpenAIChatAdapter:
    """
    OpenAI-compatible chat-completions client (default model: gpt-oss-120b).

    The base URL is expected to include the API version prefix
    (e.g. ``https://api.openai.com/v1``), matching the OpenAI SDK
    convention. This adapter only appends the endpoint name, so
    `POST {base_url}/chat/completions` accepting the standard OpenAI
    request shape, with a `response_format` chosen by `LLM_JSON_MODE`
    for strict JSON output. Returns the parsed JSON dict from
    choices[0].message.content, or None when the response is missing /
    malformed (caller treats None as "skip this cycle").
    """

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self._base_url = (base_url or settings.llm_api_url).rstrip("/")
        self._model = model or settings.llm_model
        self._json_mode = settings.llm_json_mode
        self._reasoning_effort = settings.llm_reasoning_effort
        headers: dict[str, str] = {"Content-Type": "application/json"}
        key = api_key or settings.llm_api_key
        if key:
            headers["Authorization"] = f"Bearer {key}"
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers=headers,
            timeout=timeout if timeout is not None else settings.llm_timeout_s,
        )

    async def chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.0,
        }
        if (response_format := _response_format(self._json_mode)) is not None:
            body["response_format"] = response_format
        if self._reasoning_effort:
            body["reasoning_effort"] = self._reasoning_effort
        try:
            resp = await self._client.post("/chat/completions", json=body)
        except httpx.RequestError as e:
            log.warning("llm request failed: %s", e)
            return None
        if resp.status_code >= 400:
            log.warning("llm HTTP %s: %s", resp.status_code, resp.text[:500])
            return None

        try:
            content = resp.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as e:
            log.warning("llm response missing content: %s", e)
            return None

        if not isinstance(content, str):
            log.warning("llm returned no text content")
            return None

        try:
            parsed = json.loads(_strip_code_fence(content))
            if not isinstance(parsed, dict):
                log.warning("llm returned non-object JSON: %s", type(parsed).__name__)
                return None
            return parsed
        except json.JSONDecodeError as e:
            log.warning("llm returned malformed JSON: %s", e)
            return None

    async def aclose(self) -> None:
        await self._client.aclose()


def _response_format(mode: str) -> dict[str, Any] | None:
    if mode == "json_object":
        return {"type": "json_object"}
    if mode == "json_schema":
        # Any JSON object; the prompt describes the actual shape.
        return {
            "type": "json_schema",
            "json_schema": {"name": "response", "schema": {"type": "object"}},
        }
    return None


def _strip_code_fence(content: str) -> str:
    """Unwrap ```json ... ``` blocks some local models emit around JSON."""
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return text.strip()
