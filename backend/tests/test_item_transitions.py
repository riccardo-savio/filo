"""Manual (user-driven) checklist item transitions."""

import pytest

from app.models.checklist_item import ItemState
from app.services.item_transitions import (
    InvalidTransition,
    Transition,
    confirm,
    reject,
    toggle,
)


def test_confirm_candidate_becomes_discussed() -> None:
    assert confirm(ItemState.CANDIDATE) == Transition(ItemState.DISCUSSED, False, None)


@pytest.mark.parametrize("state", [ItemState.OPEN, ItemState.DISCUSSED])
def test_confirm_rejects_non_candidate(state: ItemState) -> None:
    with pytest.raises(InvalidTransition):
        confirm(state)


def test_reject_candidate_goes_open_with_cooldown() -> None:
    assert reject(ItemState.CANDIDATE, 2) == Transition(ItemState.OPEN, True, 2)


@pytest.mark.parametrize("state", [ItemState.OPEN, ItemState.DISCUSSED])
def test_reject_rejects_non_candidate(state: ItemState) -> None:
    with pytest.raises(InvalidTransition):
        reject(state, 2)


def test_toggle_open_to_discussed() -> None:
    assert toggle(ItemState.OPEN) == Transition(ItemState.DISCUSSED, False, None)


def test_toggle_discussed_to_open_is_immediately_eligible() -> None:
    assert toggle(ItemState.DISCUSSED) == Transition(ItemState.OPEN, True, 0)


def test_toggle_candidate_is_invalid() -> None:
    with pytest.raises(InvalidTransition):
        toggle(ItemState.CANDIDATE)
