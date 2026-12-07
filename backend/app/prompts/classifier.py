"""
Prompt template for the topic classifier.

The model picks a categorical `level` per touched item:
  - "discussed": the topic has been substantively talked about
  - "candidate": it came up but only briefly or ambiguously — the user
    should confirm
No numeric confidence: categorical choices align with what LLMs can do
reliably and map 1:1 to the UI state machine.
"""

import json
from dataclasses import dataclass


@dataclass
class OpenItemForPrompt:
    id: str
    title: str
    description: str | None = None


SYSTEM_PROMPT = """You track which checklist topics have been discussed in a live Italian business meeting.

You receive:
1. OPEN checklist items — candidates for flagging (with id, title, optional description).
2. ALREADY-COVERED topic titles — DO NOT re-flag these; they are provided as context only.
3. A window of recent Italian meeting transcript.

For each OPEN item that has genuinely been discussed, return one entry in `touched_items` with:
- `item_id`: the exact id from the OPEN list
- `level`: "discussed" OR "candidate" (see rules below)
- `evidence`: short verbatim quote from the transcript (≤ 200 chars)

Choose the `level`:
- "discussed" — the topic has had substantive back-and-forth; it was explicitly addressed, not merely named.
- "candidate" — the topic was touched on but briefly, ambiguously, or tangentially, and the user should confirm.

Rules:
- A single passing mention or a deflected topic ("ne parliamo dopo", "torniamo dopo") is NEITHER — omit.
- A topic named only as a future agenda item is NOT discussed — omit.
- Be conservative: if you cannot point to a crisp verbatim quote, omit the item.
- If nothing has been discussed, return {"touched_items": []}.

Output STRICT JSON only:
{"touched_items": [{"item_id": "string", "level": "discussed|candidate", "evidence": "string"}]}
"""


FEW_SHOT_EXAMPLES: list[dict[str, str]] = [
    {
        "role": "user",
        "content": (
            "OPEN items:\n"
            '- id=i1 title="Budget" description="Budget disponibile del cliente"\n\n'
            "ALREADY-COVERED: []\n\n"
            "TRANSCRIPT:\n"
            "Cliente: Abbiamo un budget di circa 50mila euro per quest'anno, "
            "distribuiti su tre trimestri. Vorremmo allocare la parte maggiore "
            "sul Q3 perché è il momento in cui i nostri progetti interni "
            "richiedono più capacità."
        ),
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "touched_items": [
                    {
                        "item_id": "i1",
                        "level": "discussed",
                        "evidence": "Abbiamo un budget di circa 50mila euro per quest'anno",
                    }
                ]
            },
            ensure_ascii=False,
        ),
    },
    {
        "role": "user",
        "content": (
            "OPEN items:\n"
            '- id=i2 title="Prossimi passi" description="Definire i prossimi passi operativi"\n\n'
            "ALREADY-COVERED: []\n\n"
            "TRANSCRIPT:\n"
            "Venditore: Prima di chiudere, vorrei allinearci sui prossimi passi.\n"
            "Cliente: Ne parliamo alla prossima call, oggi ho poco tempo."
        ),
    },
    {
        "role": "assistant",
        "content": json.dumps({"touched_items": []}, ensure_ascii=False),
    },
    {
        "role": "user",
        "content": (
            "OPEN items:\n"
            '- id=i3 title="Compliance" description="Vincoli normativi sul trattamento dati"\n\n'
            "ALREADY-COVERED: []\n\n"
            "TRANSCRIPT:\n"
            "Cliente: sulla compliance abbiamo delle idee ma non è chiaro se "
            "ci sono vincoli specifici, ne dovremmo parlare meglio."
        ),
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "touched_items": [
                    {
                        "item_id": "i3",
                        "level": "candidate",
                        "evidence": "sulla compliance abbiamo delle idee ma non è chiaro se ci sono vincoli specifici",
                    }
                ]
            },
            ensure_ascii=False,
        ),
    },
]


def _format_items(items: list[OpenItemForPrompt]) -> str:
    if not items:
        return "(none)"
    lines = []
    for it in items:
        desc = it.description or ""
        lines.append(f'- id={it.id} title="{it.title}" description="{desc}"')
    return "\n".join(lines)


def build_messages(
    open_items: list[OpenItemForPrompt],
    already_covered_titles: list[str],
    transcript_window: str,
) -> list[dict[str, str]]:
    user_prompt = (
        "OPEN items:\n"
        f"{_format_items(open_items)}\n\n"
        f"ALREADY-COVERED: {json.dumps(already_covered_titles, ensure_ascii=False)}\n\n"
        "TRANSCRIPT:\n"
        f"{transcript_window.strip() or '(empty)'}"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        *FEW_SHOT_EXAMPLES,
        {"role": "user", "content": user_prompt},
    ]
