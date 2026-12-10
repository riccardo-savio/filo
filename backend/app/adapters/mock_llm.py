"""
Deterministic stand-in for the LLM, selected with ``LLM_PROVIDER=mock``.

It lets anyone run Filo end to end without a model server: the classifier
is a keyword-overlap heuristic, the corrector returns its input unchanged and
the extractor never suggests anything and the notes writer copies new
sentences of the transcript into an "Appunti" section. It recognises which
prompt it was given by the system message, and reads the items and transcript
back from the user message produced by ``app.prompts.classifier.build_messages``
(or ``app.prompts.notes.build_messages``).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.prompts import classifier, corrector, extractor, notes, wiki_page, wiki_plan
from app.services.note_rules import normalize
from app.services.wiki_files import join_frontmatter, split_frontmatter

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


_SECTION_LINE = re.compile(r"^## \[(\S+)\] (.*)$")
_BLOCK_LINE = re.compile(r"^- \[\S+\] \((?:llm|user)\) (.*)$")
_NOTES_SECTION_TITLE = "Appunti"
_NOTES_MIN_WORDS = 4
_NOTES_MAX_ADDS = 3


def _notes(user_prompt: str) -> dict[str, Any]:
    """Add the transcript's sentences that are not in the notes yet."""
    head, _, transcript = user_prompt.partition("\nTRANSCRIPT:\n")
    notes_part, _, removed_part = head.partition("\nREMOVED BY USER:\n")
    known: set[str] = set()
    section: str | None = None
    for line in notes_part.splitlines():
        if m := _SECTION_LINE.match(line):
            if normalize(m.group(2)) == normalize(_NOTES_SECTION_TITLE):
                section = m.group(1)
        elif m := _BLOCK_LINE.match(line):
            known.add(normalize(m.group(1)))
    for line in removed_part.splitlines():
        if line.startswith("- "):
            known.add(normalize(line[2:]))

    texts: list[str] = []
    for sentence in _SENTENCE_END.split(transcript.strip()):
        key = normalize(sentence)
        if len(sentence.split()) < _NOTES_MIN_WORDS or key in known:
            continue
        known.add(key)
        texts.append(sentence.strip())
        if len(texts) == _NOTES_MAX_ADDS:
            break
    if not texts:
        return {"ops": []}

    ops: list[dict[str, Any]] = []
    if section is None:
        section = "n1"
        ops.append({"op": "add_section", "ref": section, "title": _NOTES_SECTION_TITLE})
    ops.extend({"op": "add_block", "section": section, "text": t} for t in texts)
    return {"ops": ops}


_MEETING_LINE = re.compile(r"^MEETING: (.*) \(\d{4}-\d{2}-\d{2}\)$", re.MULTILINE)
_INDEX_LINK = re.compile(r"^- \[\[(.+?)\]\]", re.MULTILINE)
_LINK_DATE = re.compile(r"\[\[riunioni/(\d{4}-\d{2}-\d{2})-")


def _wiki_plan(user_prompt: str) -> dict[str, Any]:
    """Plan a single page named after the meeting."""
    match = _MEETING_LINE.search(user_prompt)
    title = match.group(1).strip() if match else "Riunione"
    index = user_prompt.partition("\nINDEX:\n")[2].partition("\nMEETING: ")[0]
    known = {name.strip().casefold() for name in _INDEX_LINK.findall(index)}
    action = "update" if title.casefold() in known else "create"
    return {"pages": [{"name": title, "action": action, "reason": "Riunione"}]}


def _section(user_prompt: str, start: str, end: str) -> str:
    return user_prompt.partition(f"\n{start}\n")[2].partition(f"\n{end}\n")[0]


def _wiki_page(user_prompt: str) -> dict[str, Any]:
    """Keep the current body and append the notes under a dated heading."""
    link = user_prompt.partition("\nMEETING LINK: ")[2].partition("\n")[0].strip()
    current = _section(user_prompt, "CURRENT CONTENT:", "NOTES:")
    notes_part = _section(user_prompt, "NOTES:", "TRANSCRIPT:")
    body = "" if current == "(new page)" else split_frontmatter(current)[1].rstrip("\n")
    present = {line.strip() for line in body.splitlines()}
    day_match = _LINK_DATE.search(link)
    heading = f"## {day_match.group(1) if day_match else link}"
    additions = [
        f"{line.strip()} ({link})"
        for line in notes_part.splitlines()
        if line.strip().startswith("- ") and f"{line.strip()} ({link})" not in present
    ]
    if additions:
        if heading not in present:
            body = f"{body}\n\n{heading}" if body else heading
        body = body + "\n" + "\n".join(additions)
    meta = {"tipo": "tema", "sintesi": f"Appunti da {link}"}
    return {"content": join_frontmatter(meta, body + "\n")}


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
        if system == notes.SYSTEM_PROMPT:
            return _notes(user)
        if system == wiki_plan.SYSTEM_PROMPT:
            return _wiki_plan(user)
        if system == wiki_page.SYSTEM_PROMPT:
            return _wiki_page(user)
        return None

    async def aclose(self) -> None:
        pass
