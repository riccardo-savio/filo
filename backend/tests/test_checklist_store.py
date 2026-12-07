"""DB helpers for checklist items."""

from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services.checklist_store import next_item_order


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
