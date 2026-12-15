"""Pick the LLM adapter configured by ``LLM_PROVIDER``."""

from app.adapters.llm import LLMAdapter, OpenAIChatAdapter
from app.adapters.mock_llm import MockLLMAdapter
from app.core.config import settings


def make_llm_adapter(timeout: float | None = None) -> LLMAdapter:
    if settings.llm_provider == "mock":
        return MockLLMAdapter()
    return OpenAIChatAdapter(timeout=timeout)
