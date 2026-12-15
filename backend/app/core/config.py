from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Base URLs are expected to include the API version prefix
    # (e.g. https://api.openai.com/v1), matching the OpenAI SDK convention.
    transcription_api_url: str = "http://localhost:8001/v1"
    transcription_model: str = "voxtral-mini-3b"
    transcription_api_key: str = ""

    # "openai": any OpenAI-compatible chat-completions server (settings
    # below). "mock": deterministic keyword matcher, no server needed.
    llm_provider: Literal["openai", "mock"] = "openai"
    llm_api_url: str = "http://localhost:8002/v1"
    llm_model: str = "gpt-oss-120b"
    llm_api_key: str = ""
    # How JSON output is requested from the LLM server:
    # "json_object" (vLLM, OpenAI), "json_schema" (LM Studio rejects
    # json_object), or "none" (no response_format, rely on the prompt).
    llm_json_mode: Literal["json_object", "json_schema", "none"] = "json_object"
    # Sent as `reasoning_effort` when set (gpt-oss: low/medium/high).
    # Empty = not sent; models without reasoning ignore it anyway.
    llm_reasoning_effort: str = ""
    # Local servers may load the model on the first call, which can take
    # longer than a warm request.
    llm_timeout_s: float = 30.0

    classifier_period_s: int = 12
    classifier_min_new_words: int = 20
    classifier_window_s: int = 90
    # Cycles a rejected candidate is excluded from classifier consideration.
    reject_cooldown_cycles: int = 2

    # Dev-only: forward internal events (classifier/corrector ticks, LLM
    # responses) to the WebSocket so the UI can render a log pane.
    dev_log_to_ws: bool = True

    # Transcript corrector: a second LLM pass that cleans the tail of the
    # transcript (boundary artifacts, overlap repeats, punctuation).
    corrector_period_s: int = 12
    corrector_window_chars: int = 800
    corrector_min_new_words: int = 15

    # Topic extractor: proposes new checklist items and re-evaluates the
    # ones still pending acceptance. Suggestions from the LLM carry a
    # categorical `confidence` — "low" results are always dropped; "medium"
    # and "high" are surfaced to the user.
    extractor_period_s: int = 30
    extractor_window_s: int = 120
    extractor_min_new_words: int = 40

    # Live notes: the LLM adds terse lines to the session's notes (never
    # touching what the user wrote).
    notes_period_s: int = 20
    notes_window_s: int = 120
    notes_min_new_words: int = 30

    # Personal wiki: a markdown folder (git-tracked, read in Obsidian) that an
    # LLM updates when a meeting ends. Callers expand `~` with expanduser().
    wiki_enabled: bool = True
    wiki_dir: str = "~/FiloWiki"
    wiki_max_pages_per_ingest: int = 8
    wiki_llm_timeout_s: float = 120.0
    wiki_transcript_max_chars: int = 40000

    database_url: str = "sqlite:///./filo.db"
    cors_origins: str = "http://localhost:5173"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
