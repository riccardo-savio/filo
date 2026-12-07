"""
Topic classifier service.

Split into two layers so the rule logic is unit-testable without mocking
asyncio, databases, or HTTP:

  1. ClassifierRules — pure, synchronous: given a snapshot of items and
     a parsed LLM response, returns a list of state updates to apply.
     This is what `tests/test_classifier_rules.py` exercises.

  2. ClassifierScheduler (implemented inside SessionRuntime) owns the
     asyncio timer loop, calls LLMAdapter, and applies the updates.

The LLM picks a categorical `level` per flagged item: either "discussed"
(auto-mark) or "candidate" (needs user confirmation). No numeric
thresholds — categorical choices align with what LLMs do reliably.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from app.models.checklist_item import ItemState

log = logging.getLogger(__name__)


_LEVEL_TO_STATE: dict[str, ItemState] = {
    "discussed": ItemState.DISCUSSED,
    "candidate": ItemState.CANDIDATE,
}


@dataclass
class ItemSnapshot:
    id: str
    title: str
    description: str | None
    state: ItemState
    cooldown_cycles: int


@dataclass
class ItemUpdate:
    id: str
    state: ItemState | None = None
    evidence: str | None = None
    cooldown_cycles: int | None = None


class ClassifierRules:
    def eligible_items(self, items: list[ItemSnapshot]) -> list[ItemSnapshot]:
        """Items the LLM is allowed to consider: OPEN, cooldown = 0."""
        return [
            i for i in items if i.state == ItemState.OPEN and i.cooldown_cycles == 0
        ]

    def already_covered_titles(self, items: list[ItemSnapshot]) -> list[str]:
        """Sent to the LLM as 'do not re-flag' context."""
        return [
            i.title
            for i in items
            if i.state in (ItemState.DISCUSSED, ItemState.CANDIDATE)
        ]

    def apply_response(
        self,
        items: list[ItemSnapshot],
        llm_response: dict[str, Any] | None,
    ) -> list[ItemUpdate]:
        """
        Compute updates for one classifier cycle.

        - Cooldown counters are ticked down every cycle regardless of whether
          the LLM returned anything, so a malformed response still advances
          the reject cooldown.
        - OPEN + eligible items are state-transitioned based on the LLM's
          categorical `level` field.
        - Items in CANDIDATE or DISCUSSED are never touched by the classifier;
          only manual user actions can move them.
        """
        updates: list[ItemUpdate] = []

        # 1. Tick cooldowns first (applies even when llm_response is None).
        for item in items:
            if item.cooldown_cycles > 0:
                updates.append(
                    ItemUpdate(id=item.id, cooldown_cycles=item.cooldown_cycles - 1)
                )

        if llm_response is None:
            return updates

        touched = llm_response.get("touched_items")
        if not isinstance(touched, list):
            log.warning("llm response missing 'touched_items' list")
            return updates

        by_id = {i.id: i for i in items}
        for entry in touched:
            if not isinstance(entry, dict):
                continue
            item_id = entry.get("item_id")
            level = entry.get("level")
            if not isinstance(item_id, str):
                continue
            if level not in _LEVEL_TO_STATE:
                continue

            target = by_id.get(item_id)
            if target is None:
                log.debug("llm flagged unknown item_id=%s", item_id)
                continue
            if target.state != ItemState.OPEN:
                continue
            if target.cooldown_cycles > 0:
                continue

            evidence = entry.get("evidence")
            updates.append(
                ItemUpdate(
                    id=target.id,
                    state=_LEVEL_TO_STATE[level],
                    evidence=evidence
                    if isinstance(evidence, str) and evidence.strip()
                    else None,
                )
            )
        return updates
