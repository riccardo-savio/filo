"""
Database helpers for checklist items, shared by the API and the runtime.

The functions taking an ``OrmSession`` compose inside a caller's session.
The ``load_*`` / ``save_*`` / ``pause_session`` wrappers open their own
short-lived session: they are what async code hands to ``asyncio.to_thread``
so the blocking SQLite I/O never runs on the event loop.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.core.db import SessionLocal
from app.models.checklist_item import ChecklistItem, ItemState
from app.models.session import Session as SessionModel
from app.schemas.checklist import ChecklistItemOut
from app.services.notes_lock import NOTES_WRITE_LOCK
from app.services.topic_classifier import ItemSnapshot, ItemUpdate


def next_item_order(db: OrmSession, session_id: str) -> int:
    """Position for a new item appended to the session's checklist."""
    current_max = db.scalar(
        select(func.max(ChecklistItem.order)).where(
            ChecklistItem.session_id == session_id
        )
    )
    return 0 if current_max is None else current_max + 1


def _items(db: OrmSession, session_id: str) -> list[ChecklistItem]:
    return list(
        db.scalars(
            select(ChecklistItem)
            .where(ChecklistItem.session_id == session_id)
            .order_by(ChecklistItem.order)
        )
    )


def snapshot_items(db: OrmSession, session_id: str) -> list[ItemSnapshot]:
    return [
        ItemSnapshot(
            id=r.id,
            title=r.title,
            description=r.description,
            state=r.state,
            cooldown_cycles=r.cooldown_cycles,
        )
        for r in _items(db, session_id)
    ]


def apply_updates(db: OrmSession, updates: list[ItemUpdate]) -> None:
    for u in updates:
        row = db.get(ChecklistItem, u.id)
        if row is None:
            continue
        # The LLM call ran on a snapshot: if the user confirmed, rejected or
        # toggled the item meanwhile, their action wins over the classifier.
        still_eligible = row.state == ItemState.OPEN and row.cooldown_cycles == 0
        if u.state is not None and still_eligible:
            row.state = u.state
            if u.evidence is not None:
                row.evidence = u.evidence
        if u.cooldown_cycles is not None:
            row.cooldown_cycles = u.cooldown_cycles
    db.commit()


def serialize_items(db: OrmSession, session_id: str) -> list[dict[str, Any]]:
    return [
        ChecklistItemOut.model_validate(r).model_dump(mode="json")
        for r in _items(db, session_id)
    ]


# ----------------------------------------------------- self-contained wrappers


def load_snapshot(session_id: str) -> list[ItemSnapshot]:
    with SessionLocal() as db:
        return snapshot_items(db, session_id)


def save_updates(updates: list[ItemUpdate]) -> None:
    with SessionLocal() as db:
        apply_updates(db, updates)


def load_serialized(session_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        return serialize_items(db, session_id)


def pause_session(session_id: str, transcript: str) -> None:
    """Persist the transcript so far; the session stays open for a resume."""
    with SessionLocal() as db:
        sess = db.get(SessionModel, session_id)
        if sess is not None:
            sess.transcript = transcript
            db.commit()


def load_transcript(session_id: str) -> str:
    with SessionLocal() as db:
        sess = db.get(SessionModel, session_id)
        return (sess.transcript or "") if sess is not None else ""


def mark_ended(session_id: str) -> bool:
    """Set ``ended_at`` if unset. True only when this call set it.

    Holds the notes write lock, so an in-flight LLM notes write either lands
    before the end or sees the session ended and is dropped.
    """
    with NOTES_WRITE_LOCK, SessionLocal() as db:
        sess = db.get(SessionModel, session_id)
        if sess is None or sess.ended_at is not None:
            return False
        sess.ended_at = datetime.now(UTC)
        db.commit()
        return True
