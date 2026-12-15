from pydantic import BaseModel

from app.models.wiki_run import RunStatus


class WikiPageOut(BaseModel):
    name: str
    action: str
    outcome: str
    path: str | None  # absolute
    removed: list[str]
    error: str | None


class WikiRunOut(BaseModel):
    status: RunStatus
    error: str | None
    meeting_path: str | None  # absolute
    transcript_path: str | None  # absolute
    pages: list[WikiPageOut]
    can_retry: bool
    can_revert: bool


class WikiRunSummaryOut(BaseModel):
    session_id: str
    status: RunStatus
    review: int  # pages "da controllare"
    failed: int  # failed + conflicting pages
