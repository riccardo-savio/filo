"""
In-memory store for extracted topic suggestions belonging to an active session.

Suggestions are ephemeral by design — they don't hit the DB until the user
accepts one (which turns it into a real ChecklistItem). Rejected titles are
kept (normalized) for the life of the session so the extractor doesn't
re-push them. The extractor may also *expire* a suggestion if the
conversation moved on — that removes it silently without entering the
rejected set (the user never decided on it).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.schemas.suggestion import SuggestionOut

ConfidenceLevel = Literal["high", "medium"]


def normalize_title(t: str) -> str:
    return " ".join(t.lower().split())


@dataclass
class Suggestion:
    id: str
    title: str
    description: str | None
    rationale: str
    evidence: str | None
    confidence: ConfidenceLevel | None = None

    def to_out(self) -> SuggestionOut:
        return SuggestionOut(
            id=self.id,
            title=self.title,
            description=self.description,
            rationale=self.rationale,
            evidence=self.evidence,
            confidence=self.confidence,
        )


@dataclass
class SuggestionStore:
    _by_id: dict[str, Suggestion] = field(default_factory=dict)
    _rejected_norms: set[str] = field(default_factory=set)

    def active(self) -> list[Suggestion]:
        return list(self._by_id.values())

    def rejected_norms(self) -> list[str]:
        return sorted(self._rejected_norms)

    def merge(self, incoming: list[Suggestion], existing_item_titles: list[str]) -> int:
        """Add `incoming` suggestions that aren't duplicates. Returns added count."""
        current = {normalize_title(s.title) for s in self._by_id.values()}
        existing = {normalize_title(t) for t in existing_item_titles}
        added = 0
        for s in incoming:
            n = normalize_title(s.title)
            if not n:
                continue
            if n in current or n in existing or n in self._rejected_norms:
                continue
            self._by_id[s.id] = s
            current.add(n)
            added += 1
        return added

    def pop(self, suggestion_id: str) -> Suggestion | None:
        """User accepted — remove and return (caller promotes to checklist item)."""
        return self._by_id.pop(suggestion_id, None)

    def reject(self, suggestion_id: str) -> Suggestion | None:
        """User rejected — remove and remember the normalized title."""
        s = self._by_id.pop(suggestion_id, None)
        if s is not None:
            self._rejected_norms.add(normalize_title(s.title))
        return s

    def expire(self, suggestion_id: str) -> bool:
        """Extractor declared the suggestion obsolete — remove silently."""
        return self._by_id.pop(suggestion_id, None) is not None

    def drop_matching(self, title: str) -> None:
        """Remove any active suggestion whose title now matches `title`
        (called when the user adds an item manually that overlaps)."""
        n = normalize_title(title)
        for sid, s in list(self._by_id.items()):
            if normalize_title(s.title) == n:
                del self._by_id[sid]
