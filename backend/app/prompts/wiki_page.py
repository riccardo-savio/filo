"""
Prompt template for the wiki "page" step: one call per planned page.

The model receives the current page (if any) plus the meeting notes and
transcript and returns the complete updated page.

The user message format is a contract with ``adapters/mock_llm.py``, which
re-parses it: change both together.
"""

import json

SYSTEM_PROMPT = """You write one page of a personal markdown wiki, in Italian. You receive the page to write and the material of a meeting that just ended.

You receive:
1. WIKI RULES — the conventions of this wiki; follow them.
2. PAGE, REASON — the page name and why this meeting touches it.
3. MEETING LINK — a wiki link to the meeting, e.g. [[riunioni/2026-03-04-sync-acme]].
4. EXISTING PAGES — the only pages you may link to.
5. CURRENT CONTENT — the page as it is now, or "(new page)".
6. NOTES and TRANSCRIPT — what was said.

Rules:
- Return the COMPLETE page: YAML frontmatter followed by the markdown body.
- Keep every existing line. If a line is outdated, annotate it (e.g. "(superato il 2026-03-04)") instead of deleting it.
- Keep hand-written text exactly as it is. Integrate the new facts into the page; do not rewrite it.
- Cite the MEETING LINK next to each new fact.
- Link ([[name]]) only to EXISTING PAGES or to the page itself. Never invent links.
- Add only what the meeting genuinely states. No speculation.

Output STRICT JSON only:
{"content": "the full page, frontmatter included"}
"""


def _user_message(
    rules: str,
    page_name: str,
    reason: str,
    meeting_link: str,
    existing_names: list[str],
    current: str | None,
    notes_md: str,
    transcript: str,
) -> str:
    existing = "\n".join(f"- {n}" for n in existing_names) or "(none)"
    return (
        f"WIKI RULES:\n{rules}\n"
        f"PAGE: {page_name}\n"
        f"REASON: {reason}\n"
        f"MEETING LINK: {meeting_link}\n"
        f"EXISTING PAGES:\n{existing}\n"
        f"CURRENT CONTENT:\n{current or '(new page)'}\n"
        f"NOTES:\n{notes_md or '(none)'}\n"
        f"TRANSCRIPT:\n{transcript or '(empty)'}"
    )


_FEW_SHOT_CURRENT = (
    "---\ntipo: cliente\nsintesi: Cliente di logistica\n---\n\n"
    "# Acme\n\n- Referente tecnico: Rossi\n"
)

FEW_SHOT_EXAMPLES: list[dict[str, str]] = [
    {
        "role": "user",
        "content": _user_message(
            "Una pagina per cliente e per progetto.",
            "Acme",
            "Nuova data di go-live.",
            "[[riunioni/2026-03-04-sync-acme]]",
            ["Acme", "Rossi"],
            _FEW_SHOT_CURRENT,
            "- Go-live spostato a maggio",
            "Per Acme il go-live slitta a maggio.",
        ),
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "content": (
                    "---\ntipo: cliente\nsintesi: Cliente di logistica\n---\n\n"
                    "# Acme\n\n- Referente tecnico: [[Rossi]]\n"
                    "- Go-live spostato a maggio ([[riunioni/2026-03-04-sync-acme]])\n"
                )
            },
            ensure_ascii=False,
        ),
    },
]


def build_messages(
    rules: str,
    page_name: str,
    reason: str,
    meeting_link: str,
    existing_names: list[str],
    current: str | None,
    notes_md: str,
    transcript: str,
) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        *FEW_SHOT_EXAMPLES,
        {
            "role": "user",
            "content": _user_message(
                rules,
                page_name,
                reason,
                meeting_link,
                existing_names,
                current,
                notes_md,
                transcript,
            ),
        },
    ]
