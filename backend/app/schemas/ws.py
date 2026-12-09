from typing import Literal

from pydantic import BaseModel

from app.schemas.checklist import ChecklistItemOut
from app.schemas.notes import NoteSectionOut
from app.schemas.suggestion import SuggestionOut


class TranscriptSet(BaseModel):
    """Full current transcript (raw with latest correction spliced in).
    We send this on every change so corrections can replace earlier raw."""

    type: Literal["transcript_set"] = "transcript_set"
    text: str


class ChecklistDelta(BaseModel):
    type: Literal["checklist_delta"] = "checklist_delta"
    items: list[ChecklistItemOut]


class SuggestionsSet(BaseModel):
    type: Literal["suggestions_set"] = "suggestions_set"
    suggestions: list[SuggestionOut]


class NotesSet(BaseModel):
    type: Literal["notes_set"] = "notes_set"
    sections: list[NoteSectionOut]


class DevLogEvent(BaseModel):
    """Dev-phase only: backend-internal event stream for the UI log pane."""

    type: Literal["log"] = "log"
    source: str  # "classifier" | "corrector" | "audio"
    level: Literal["debug", "info", "warn", "error"] = "info"
    message: str


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    message: str
