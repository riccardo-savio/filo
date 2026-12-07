"""
Deterministic stand-in for the LLM, selected with ``LLM_PROVIDER=mock``.

It lets anyone run Filo end to end without a model server: the classifier
is a keyword-overlap heuristic, the corrector returns its input unchanged and
the extractor never suggests anything. It recognises which prompt it was given
by the system message, and reads the items and transcript back from the user
message produced by ``app.prompts.classifier.build_messages``.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.prompts import classifier, corrector, extractor

# Share of an item's keywords that must appear in the transcript.
DISCUSSED_SCORE = 0.5
CANDIDATE_SCORE = 0.25

# Keywords are compared on their first letters, so "valore"/"valori" and
# "commerciale"/"commerciali" match.
_STEM_LEN = 5
_MIN_TOKEN_LEN = 4
# Compared after accents are stripped, hence "perche", "pero".
# fmt: off
_STOPWORDS = frozenset({
    "alla", "alle", "allo", "anche", "come", "cosa", "della", "delle", "dello",
    "degli", "dove", "nella", "nelle", "nello", "negli", "nostro", "nostra",
    "perche", "pero", "quale", "quando", "quanto", "questo", "questa", "sono",
    "stato", "tutti", "tutto",
})
# fmt: on

_ITEM_LINE = re.compile(r'^- id=(\S+) title="(.*)" description="(.*)"$', re.MULTILINE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# Evidence is quoted in the UI: keep it to a short excerpt even when the
# transcript has no punctuation (e.g. Chrome's speech recognition).
EVIDENCE_MAX_CHARS = 200
_CONTEXT_CHARS = 60


def _stems(text: str) -> set[str]:
    folded = unicodedata.normalize("NFKD", text.lower())
    ascii_only = "".join(c for c in folded if not unicodedata.combining(c))
    return {
        token[:_STEM_LEN]
        for token in re.findall(r"[a-z]+", ascii_only)
        if len(token) >= _MIN_TOKEN_LEN and token not in _STOPWORDS
    }


def _excerpt(sentence: str, keywords: set[str]) -> str:
    """Cut ``sentence`` to a window starting shortly before the first keyword."""
    if len(sentence) <= EVIDENCE_MAX_CHARS:
        return sentence
    words = list(re.finditer(r"\S+", sentence))
    hit = next((w for w in words if _stems(w.group()) & keywords), words[0])
    first = next(w for w in words if w.end() > hit.start() - _CONTEXT_CHARS)
    budget = EVIDENCE_MAX_CHARS - 2  # room for the ellipses
    kept = [
        w
        for w in words
        if first.start() <= w.start() and w.end() - first.start() <= budget
    ]
    if not kept:  # a single word longer than the limit
        return sentence[first.start() : first.start() + budget] + "…"
    text = sentence[kept[0].start() : kept[-1].end()]
    prefix = "…" if kept[0].start() > 0 else ""
    suffix = "…" if kept[-1].end() < len(sentence) else ""
    return prefix + text + suffix


def _classify(user_prompt: str) -> dict[str, Any]:
    _, _, transcript = user_prompt.partition("TRANSCRIPT:\n")
    sentences = [s for s in _SENTENCE_END.split(transcript.strip()) if s]
    said = _stems(transcript)

    touched: list[dict[str, Any]] = []
    for item_id, title, description in _ITEM_LINE.findall(user_prompt):
        keywords = _stems(f"{title} {description}")
        matched = keywords & said
        if not keywords or not matched:
            continue
        score = len(matched) / len(keywords)
        if score < CANDIDATE_SCORE:
            continue
        # Prefer the sentence naming the topic's title, then the one covering
        # most matched keywords (first on ties).
        named = _stems(title) & matched
        evidence = max(
            sentences,
            key=lambda s: (len(_stems(s) & named), len(_stems(s) & matched)),
        )
        touched.append(
            {
                "item_id": item_id,
                "level": "discussed" if score >= DISCUSSED_SCORE else "candidate",
                "evidence": _excerpt(evidence, named or matched),
            }
        )
    return {"touched_items": touched}


class MockLLMAdapter:
    async def chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        system = messages[0]["content"] if messages else None
        user = messages[-1]["content"] if messages else ""
        if system == classifier.SYSTEM_PROMPT:
            return _classify(user)
        if system == corrector.SYSTEM_PROMPT:
            return {"cleaned": user.removeprefix("RAW:\n")}
        if system == extractor.SYSTEM_PROMPT:
            return {"obsolete": [], "new": []}
        return None

    async def aclose(self) -> None:
        pass
