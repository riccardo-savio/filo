"""
Manual (user-driven) checklist item transitions.

The classifier moves items only from ``open`` (see ``ClassifierRules``);
everything else is a user decision:

- confirm: ``candidate`` → ``discussed``
- reject:  ``candidate`` → ``open``, with a cooldown before the classifier
  may flag the item again
- toggle:  ``open`` ↔ ``discussed``; un-discussing makes the item eligible
  again immediately

These are pure functions over the current state, so the rules are testable
without a database; ``apply_transition`` writes the result onto a row.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models.checklist_item import ChecklistItem, ItemState


class InvalidTransition(Exception):
    """The requested transition is not allowed from the item's state."""


@dataclass(frozen=True)
class Transition:
    state: ItemState
    clear_evidence: bool
    cooldown_cycles: int | None


def confirm(state: ItemState) -> Transition:
    if state != ItemState.CANDIDATE:
        raise InvalidTransition(f"item is {state.value}, not candidate")
    return Transition(ItemState.DISCUSSED, clear_evidence=False, cooldown_cycles=None)


def reject(state: ItemState, cooldown_cycles: int) -> Transition:
    if state != ItemState.CANDIDATE:
        raise InvalidTransition(f"item is {state.value}, not candidate")
    return Transition(
        ItemState.OPEN, clear_evidence=True, cooldown_cycles=cooldown_cycles
    )


def toggle(state: ItemState) -> Transition:
    if state == ItemState.OPEN:
        return Transition(
            ItemState.DISCUSSED, clear_evidence=False, cooldown_cycles=None
        )
    if state == ItemState.DISCUSSED:
        return Transition(ItemState.OPEN, clear_evidence=True, cooldown_cycles=0)
    raise InvalidTransition(
        "candidate items must be confirmed or rejected, not toggled"
    )


def apply_transition(item: ChecklistItem, t: Transition) -> None:
    item.state = t.state
    if t.clear_evidence:
        item.evidence = None
        item.confidence = None
    if t.cooldown_cycles is not None:
        item.cooldown_cycles = t.cooldown_cycles
