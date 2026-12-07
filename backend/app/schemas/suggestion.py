from typing import Literal

from pydantic import BaseModel


class SuggestionOut(BaseModel):
    id: str
    title: str
    description: str | None = None
    rationale: str
    evidence: str | None = None
    confidence: Literal["high", "medium"] | None = None
