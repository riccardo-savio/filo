"""DB helpers for checklist items."""

from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.checklist_item import ChecklistItem, ItemState
from app.services.checklist_store import apply_updates, next_item_order
from app.services.topic_classifier import ItemUpdate


def test_next_order_empty_session_is_zero(db: Session, session_id: str) -> None:
    assert next_item_order(db, session_id) == 0


def test_next_order_after_single_item_at_zero_is_one(
    db: Session, session_with_items: Callable[[int], str]
) -> None:
    assert next_item_order(db, session_with_items(1)) == 1


def test_next_order_after_three_items_is_three(
    db: Session, session_with_items: Callable[[int], str]
) -> None:
    assert next_item_order(db, session_with_items(3)) == 3


def test_item_added_live_after_first_item_gets_next_order(client: TestClient) -> None:
    created = client.post(
        "/api/sessions", json={"title": "Call", "items": [{"title": "Intro"}]}
    ).json()

    resp = client.post(f"/api/sessions/{created['id']}/items", json={"title": "Budget"})

    assert resp.status_code == 200
    assert resp.json()["order"] == 1


def test_classifier_update_does_not_override_a_manual_change(
    db: Session, session_with_items: Callable[[int], str]
) -> None:
    # The classifier snapshotted the item as open, then waited on the LLM;
    # meanwhile the user marked it as discussed by hand.
    session_id = session_with_items(1)
    item = db.scalars(
        select(ChecklistItem).where(ChecklistItem.session_id == session_id)
    ).one()
    item.state = ItemState.DISCUSSED
    db.commit()

    apply_updates(db, [ItemUpdate(id=item.id, state=ItemState.CANDIDATE, evidence="x")])

    db.refresh(item)
    assert item.state == ItemState.DISCUSSED
    assert item.evidence is None


def test_cooldown_tick_still_applies_to_non_open_items(
    db: Session, session_with_items: Callable[[int], str]
) -> None:
    session_id = session_with_items(1)
    item = db.scalars(
        select(ChecklistItem).where(ChecklistItem.session_id == session_id)
    ).one()
    item.cooldown_cycles = 2
    db.commit()

    apply_updates(db, [ItemUpdate(id=item.id, cooldown_cycles=1)])

    db.refresh(item)
    assert item.cooldown_cycles == 1
