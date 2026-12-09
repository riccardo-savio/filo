"""
Prompt template for the live notes writer.

Each cycle the model sees the current notes (sections and lines, each with a
short alias and its author), the lines the user deleted, and the recent
transcript, and answers with a few edit ops. ``services/note_rules.py``
enforces ownership: whatever the model does to `(user)` lines is dropped.

The user message format is a contract with ``adapters/mock_llm.py``, which
re-parses it: change both together.
"""

import json

from app.services.note_rules import NotesState

SYSTEM_PROMPT = """You keep live meeting notes for a participant in an Italian business meeting. Write the notes in Italian, as terse factual lines (facts, decisions, numbers, owners, dates), never full narrative sentences.

You receive:
1. CURRENT NOTES — sections ("## [s1] Title") each followed by lines ("- [b1] (llm) text"). `(llm)` lines are yours; `(user)` lines were written or edited by the user.
2. REMOVED BY USER — lines the user deleted. Never add them again, not even reworded.
3. TRANSCRIPT — recent meeting audio.

Rules:
- NEVER touch `(user)` lines: do not update or delete them, and do not restate what they already say.
- Add only what the transcript genuinely states. No speculation, no filler, no duplicates of existing lines (compare by meaning).
- Group lines into sections by theme. Reuse an existing section when it fits; otherwise add a section first.
- If two of YOUR OWN lines say nearly the same thing, merge them: update_block one with the combined text and delete_block the other.
- Return at most 5 ops per call. If nothing is worth noting, return no ops.

Ops (output STRICT JSON only):
{"ops": [
  {"op": "add_section", "ref": "n1", "title": "string"},
  {"op": "add_block", "section": "s1 or a ref from add_section", "text": "string"},
  {"op": "update_block", "block": "b1", "text": "string"},
  {"op": "delete_block", "block": "b1"}
]}
A new section is referenced by the `ref` you choose (n1, n2, ...) in later ops of the same answer.
"""


FEW_SHOT_EXAMPLES: list[dict[str, str]] = [
    # Add a line into a new section.
    {
        "role": "user",
        "content": (
            "CURRENT NOTES:\n(empty)\n"
            "REMOVED BY USER:\n(none)\n"
            "TRANSCRIPT:\n"
            "Cliente: il go-live lo vorremmo a marzo, non oltre, perché a aprile "
            "abbiamo la chiusura di bilancio."
        ),
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "ops": [
                    {"op": "add_section", "ref": "n1", "title": "Tempi"},
                    {
                        "op": "add_block",
                        "section": "n1",
                        "text": "Go-live richiesto a marzo (aprile: chiusura di bilancio)",
                    },
                ]
            },
            ensure_ascii=False,
        ),
    },
    # Merge two of the model's own near-duplicate lines.
    {
        "role": "user",
        "content": (
            "CURRENT NOTES:\n"
            "## [s1] Perimetro\n"
            "- [b1] (llm) Migrazione dati dal 2019\n"
            "- [b2] (llm) Si migrano i dati storici a partire dal 2019\n"
            "- [b3] (user) Esclusi i contatti marketing\n"
            "REMOVED BY USER:\n"
            "- Go-live a marzo\n"
            "TRANSCRIPT:\n"
            "Cliente: sì, i dati dal 2019 in poi, compresi gli ordini aperti."
        ),
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "ops": [
                    {
                        "op": "update_block",
                        "block": "b1",
                        "text": "Migrazione dati dal 2019, compresi gli ordini aperti",
                    },
                    {"op": "delete_block", "block": "b2"},
                ]
            },
            ensure_ascii=False,
        ),
    },
]


def make_aliases(state: NotesState) -> dict[str, str]:
    """Short LLM-facing aliases (alias -> id): sections s1.., live blocks b1.."""
    aliases: dict[str, str] = {}
    for n, section in enumerate(sorted(state.sections, key=lambda s: s.order), 1):
        aliases[f"s{n}"] = section.id
    live = [b for b in state.blocks if not b.deleted]
    section_order = {s.id: s.order for s in state.sections}
    live.sort(key=lambda b: (section_order.get(b.section_id, 0), b.order))
    for n, block in enumerate(live, 1):
        aliases[f"b{n}"] = block.id
    return aliases


def _line(text: str) -> str:
    return " ".join(text.split())


def _format_notes(state: NotesState, aliases: dict[str, str]) -> str:
    alias_of = {id_: alias for alias, id_ in aliases.items()}
    lines: list[str] = []
    for section in sorted(state.sections, key=lambda s: s.order):
        lines.append(f"## [{alias_of[section.id]}] {_line(section.title)}")
        for block in sorted(state.blocks, key=lambda b: b.order):
            if block.section_id == section.id and not block.deleted:
                lines.append(
                    f"- [{alias_of[block.id]}] ({block.author.value}) "
                    f"{_line(block.text)}"
                )
    return "\n".join(lines) if lines else "(empty)"


def _format_removed(state: NotesState) -> str:
    removed = [f"- {_line(b.text)}" for b in state.blocks if b.deleted]
    return "\n".join(removed) if removed else "(none)"


def build_messages(
    state: NotesState, aliases: dict[str, str], transcript_window: str
) -> list[dict[str, str]]:
    user_prompt = (
        "CURRENT NOTES:\n"
        f"{_format_notes(state, aliases)}\n"
        "REMOVED BY USER:\n"
        f"{_format_removed(state)}\n"
        "TRANSCRIPT:\n"
        f"{transcript_window.strip() or '(empty)'}"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        *FEW_SHOT_EXAMPLES,
        {"role": "user", "content": user_prompt},
    ]
