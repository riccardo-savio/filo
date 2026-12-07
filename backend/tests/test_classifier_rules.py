"""
Unit tests for ClassifierRules — the core PoC logic.

The classifier contract: the LLM returns one entry per touched open item,
each with `item_id`, categorical `level` ("discussed" | "candidate"), and
an optional verbatim `evidence` quote. No numeric thresholds.
"""
from app.models.checklist_item import ItemState
from app.services.topic_classifier import (
    ClassifierRules,
    ItemSnapshot,
    ItemUpdate,
)


def _rules() -> ClassifierRules:
    return ClassifierRules()


def _snap(
    item_id: str,
    state: ItemState = ItemState.OPEN,
    cooldown: int = 0,
) -> ItemSnapshot:
    return ItemSnapshot(
        id=item_id,
        title=f"Item {item_id}",
        description=None,
        state=state,
        cooldown_cycles=cooldown,
    )


def _find(updates: list[ItemUpdate], item_id: str) -> ItemUpdate | None:
    for u in updates:
        if u.id == item_id:
            return u
    return None


# ---------------------------------------------------------------------------
# Level mapping
# ---------------------------------------------------------------------------

def test_level_discussed_marks_discussed() -> None:
    items = [_snap("a")]
    resp = {
        "touched_items": [
            {"item_id": "a", "level": "discussed", "evidence": "x"}
        ]
    }
    u = _find(_rules().apply_response(items, resp), "a")
    assert u is not None
    assert u.state == ItemState.DISCUSSED
    assert u.evidence == "x"


def test_level_candidate_marks_candidate() -> None:
    items = [_snap("a")]
    resp = {
        "touched_items": [
            {"item_id": "a", "level": "candidate", "evidence": "y"}
        ]
    }
    u = _find(_rules().apply_response(items, resp), "a")
    assert u is not None
    assert u.state == ItemState.CANDIDATE
    assert u.evidence == "y"


def test_unknown_level_ignored() -> None:
    items = [_snap("a")]
    resp = {"touched_items": [{"item_id": "a", "level": "maybe"}]}
    assert _find(_rules().apply_response(items, resp), "a") is None


def test_missing_level_ignored() -> None:
    items = [_snap("a")]
    resp = {"touched_items": [{"item_id": "a", "evidence": "x"}]}
    assert _find(_rules().apply_response(items, resp), "a") is None


def test_missing_evidence_still_applies() -> None:
    items = [_snap("a")]
    resp = {"touched_items": [{"item_id": "a", "level": "discussed"}]}
    u = _find(_rules().apply_response(items, resp), "a")
    assert u is not None
    assert u.state == ItemState.DISCUSSED
    assert u.evidence is None


# ---------------------------------------------------------------------------
# Never re-flag
# ---------------------------------------------------------------------------

def test_discussed_item_never_reflagged() -> None:
    items = [_snap("a", state=ItemState.DISCUSSED)]
    resp = {
        "touched_items": [{"item_id": "a", "level": "discussed", "evidence": "x"}]
    }
    assert _find(_rules().apply_response(items, resp), "a") is None


def test_candidate_item_never_reflagged() -> None:
    items = [_snap("a", state=ItemState.CANDIDATE)]
    resp = {
        "touched_items": [{"item_id": "a", "level": "discussed", "evidence": "x"}]
    }
    assert _find(_rules().apply_response(items, resp), "a") is None


# ---------------------------------------------------------------------------
# Cooldown
# ---------------------------------------------------------------------------

def test_cooldown_item_not_flagged_and_decrements() -> None:
    items = [_snap("a", state=ItemState.OPEN, cooldown=2)]
    resp = {
        "touched_items": [{"item_id": "a", "level": "discussed", "evidence": "x"}]
    }
    u = _find(_rules().apply_response(items, resp), "a")
    assert u is not None
    assert u.cooldown_cycles == 1
    assert u.state is None


def test_cooldown_decrement_even_on_malformed_response() -> None:
    items = [_snap("a", state=ItemState.OPEN, cooldown=1)]
    u = _find(_rules().apply_response(items, None), "a")
    assert u is not None
    assert u.cooldown_cycles == 0


def test_no_cooldown_update_when_zero() -> None:
    items = [_snap("a", state=ItemState.OPEN, cooldown=0)]
    updates = _rules().apply_response(items, {"touched_items": []})
    assert _find(updates, "a") is None


# ---------------------------------------------------------------------------
# Eligibility helpers used to build the prompt
# ---------------------------------------------------------------------------

def test_eligible_items_excludes_nonopen_and_cooldown() -> None:
    items = [
        _snap("a", state=ItemState.OPEN, cooldown=0),
        _snap("b", state=ItemState.OPEN, cooldown=1),
        _snap("c", state=ItemState.CANDIDATE),
        _snap("d", state=ItemState.DISCUSSED),
    ]
    eligible_ids = [i.id for i in _rules().eligible_items(items)]
    assert eligible_ids == ["a"]


def test_already_covered_titles_includes_candidate_and_discussed() -> None:
    items = [
        _snap("a", state=ItemState.OPEN),
        _snap("b", state=ItemState.CANDIDATE),
        _snap("c", state=ItemState.DISCUSSED),
    ]
    titles = _rules().already_covered_titles(items)
    assert set(titles) == {"Item b", "Item c"}


# ---------------------------------------------------------------------------
# Malformed / hostile LLM output
# ---------------------------------------------------------------------------

def test_malformed_response_is_noop() -> None:
    items = [_snap("a")]
    assert _rules().apply_response(items, None) == []


def test_missing_touched_items_key_is_noop() -> None:
    items = [_snap("a")]
    assert _rules().apply_response(items, {"nonsense": 1}) == []


def test_unknown_item_id_is_ignored() -> None:
    items = [_snap("a")]
    resp = {
        "touched_items": [
            {"item_id": "ghost", "level": "discussed", "evidence": "x"},
            {"item_id": "a", "level": "discussed", "evidence": "y"},
        ]
    }
    updates = _rules().apply_response(items, resp)
    a = _find(updates, "a")
    assert a is not None and a.state == ItemState.DISCUSSED
    assert _find(updates, "ghost") is None


def test_entries_with_wrong_types_skipped() -> None:
    items = [_snap("a"), _snap("b")]
    resp = {
        "touched_items": [
            {"item_id": 1, "level": "discussed"},
            "not-a-dict",
            {"item_id": "a", "level": None},
            {"item_id": "b", "level": "discussed", "evidence": "y"},
        ]
    }
    updates = _rules().apply_response(items, resp)
    assert _find(updates, "a") is None
    b = _find(updates, "b")
    assert b is not None and b.state == ItemState.DISCUSSED
