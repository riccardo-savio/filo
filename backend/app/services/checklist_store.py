"""Database helpers for checklist items, shared by the API and the runtime."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.models.checklist_item import ChecklistItem, ItemState
from app.schemas.checklist import ChecklistItemOut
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
