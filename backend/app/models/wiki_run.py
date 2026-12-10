from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    REVERTED = "reverted"


class PageOutcome(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    REVIEW = "review"  # written, but lines were removed: "da controllare"
    CONFLICT = "conflict"
    FAILED = "failed"
    SKIPPED = "skipped"


class WikiRun(Base):
    """The wiki ingest of one session: one row, updated by every attempt."""

    __tablename__ = "wiki_runs"

    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[RunStatus] = mapped_column(
        SAEnum(RunStatus, name="wiki_run_status"), nullable=False
    )
    # Paths are relative to the wiki root.
    meeting_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    transcript_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    meeting_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Every "Wiki: <title>" commit of this run, oldest first, across attempts:
    # "Annulla aggiornamento" reverts them all, newest first.
    wiki_commits: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    # One dict per page: name, action, outcome, path, removed, error.
    pages: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
