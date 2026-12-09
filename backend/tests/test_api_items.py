"""REST endpoints for manual checklist item actions."""

from typing import Any

from fastapi.testclient import TestClient


def _create_session(client: TestClient, n_items: int = 2) -> dict[str, Any]:
    resp = client.post(
        "/api/sessions",
        json={
            "title": "Call",
            "items": [{"title": f"Topic {i}"} for i in range(n_items)],
        },
    )
    assert resp.status_code == 200
    body: dict[str, Any] = resp.json()
    return body


def test_toggle_open_item_marks_it_discussed_and_back(client: TestClient) -> None:
    item_id = _create_session(client)["items"][0]["id"]

    resp = client.post(f"/api/items/{item_id}/toggle")
    assert resp.status_code == 200
    assert resp.json()["state"] == "discussed"

    resp = client.post(f"/api/items/{item_id}/toggle")
    assert resp.status_code == 200
    assert resp.json()["state"] == "open"


def test_confirm_open_item_is_conflict(client: TestClient) -> None:
    item_id = _create_session(client)["items"][0]["id"]

    resp = client.post(f"/api/items/{item_id}/confirm")

    assert resp.status_code == 409
    assert resp.json()["detail"] == "item is open, not candidate"


def test_reject_unknown_item_is_not_found(client: TestClient) -> None:
    assert client.post("/api/items/nope/reject").status_code == 404


def test_session_can_be_created_without_items(client: TestClient) -> None:
    resp = client.post("/api/sessions", json={"title": "Libera", "items": []})
    assert resp.status_code == 200
    assert resp.json()["items"] == []
