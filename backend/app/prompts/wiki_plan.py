"""
Prompt template for the wiki "plan" step.

After a meeting the model sees the wiki rules, the page index, the meeting
notes and transcript, and decides which pages to create or update. A second
call per page (``wiki_page.py``) then writes each page.

The user message format is a contract with ``adapters/mock_llm.py``, which
re-parses it: change both together.
"""

import json
from datetime import date

from app.core.config import settings

SYSTEM_PROMPT = f"""You maintain a personal wiki of markdown pages about the user's work, written in Italian. A meeting just ended: choose the pages it should create or update.

You receive:
1. WIKI RULES — the conventions of this wiki; follow them.
2. INDEX — the existing pages, one per line ("- [[name]] — summary").
3. MEETING — title and date.
4. NOTES and TRANSCRIPT — what was said.

Rules:
- Plan at most {settings.wiki_max_pages_per_ingest} pages.
- Prefer updating an existing page from INDEX (use its exact name) over creating a near-duplicate.
- Create a page only for a lasting topic, person, client or project that deserves its own page.
- Do not plan pages for trivia, small talk or one-off remarks.
- Page names are short Italian titles, without slashes.
- If nothing is worth recording, return an empty list.

Output STRICT JSON only:
{{"pages": [{{"name": "string", "action": "create" | "update", "reason": "one short Italian sentence"}}]}}
"""


def _user_message(
    rules: str,
    index: str,
    meeting_title: str,
    day: date,
    notes_md: str,
    transcript: str,
) -> str:
    return (
        f"WIKI RULES:\n{rules}\n"
        f"INDEX:\n{index}\n"
        f"MEETING: {meeting_title} ({day.isoformat()})\n"
        f"NOTES:\n{notes_md or '(none)'}\n"
        f"TRANSCRIPT:\n{transcript or '(empty)'}"
    )


FEW_SHOT_EXAMPLES: list[dict[str, str]] = [
    {
        "role": "user",
        "content": _user_message(
            "Una pagina per cliente e per progetto.",
            "- [[Acme]] — Cliente di logistica",
            "Sync Acme",
            date(2026, 3, 4),
            "- Go-live a marzo\n- Referente tecnico: Rossi",
            "Per Acme il go-live resta a marzo. Il referente tecnico e Rossi. Ah, il caffe era buono.",
        ),
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "pages": [
                    {
                        "name": "Acme",
                        "action": "update",
                        "reason": "Nuova data di go-live e referente tecnico.",
                    }
                ]
            },
            ensure_ascii=False,
        ),
    },
]


def build_messages(
    rules: str,
    index: str,
    meeting_title: str,
    day: date,
    notes_md: str,
    transcript: str,
) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        *FEW_SHOT_EXAMPLES,
        {
            "role": "user",
            "content": _user_message(
                rules, index, meeting_title, day, notes_md, transcript
            ),
        },
    ]
