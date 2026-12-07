"""
Prompt template for the topic extractor.

Each extractor cycle does TWO things in one call:

  1. RE-EVALUATES the suggestions the user hasn't acted on yet and marks any
     that have become obsolete (discussed since, superseded by a new
     checklist item, contradicted, or never developed beyond a tangent).

  2. PROPOSES at most 3 genuinely-new topics, each grounded in a verbatim
     evidence quote, each tagged with a categorical `confidence` value:
     "high" | "medium" | "low". The backend drops "low" outright — surface
     only topics the model believes are genuinely discussed.
"""
import json


SYSTEM_PROMPT = """You maintain a small set of SUGGESTED checklist topics for a participant in a live Italian business meeting. Both your NEW suggestions and your decisions to mark earlier ones OBSOLETE must be explicitly grounded in the transcript.

You receive:
1. CURRENT CHECKLIST — topics already tracked. Never suggest duplicates or near-duplicates.
2. ACTIVE SUGGESTIONS — previously proposed, still pending the user's decision. Each has an id, title, description, and the evidence that originally justified it. Re-evaluate each against the latest transcript.
3. ALREADY-REJECTED — normalized titles the user dismissed earlier this session. Never re-suggest, even reworded.
4. TRANSCRIPT — recent Italian meeting audio.

RE-EVALUATION of ACTIVE SUGGESTIONS:
- Mark a suggestion OBSOLETE if ANY of the following holds:
   (a) a new checklist item now covers the same topic;
   (b) the conversation has resolved or dismissed the topic;
   (c) later discussion contradicts the earlier proposal;
   (d) it was only a brief tangent, never developed further.
- Any active suggestion NOT listed in `obsolete` is assumed still relevant — you do not need to restate it.
- Be conservative on obsolescence — only mark if there is clear evidence.

NEW suggestions — STRICT rules:
- Must be a topic genuinely discussed in the transcript. Passing mentions and planned-but-not-yet-discussed topics do NOT qualify.
- Must carry a CRISP verbatim evidence quote (≤ 200 chars). If no clean quote, do not propose.
- Must not duplicate checklist items, active suggestions, or rejected titles (compare by meaning, not just wording).
- Return at most 3 new suggestions per call. Quality over quantity.
- Provide a categorical `confidence`:
    - "high"   — clearly and substantively discussed with crisp evidence.
    - "medium" — discussed but briefly or ambiguously; the user should judge.
    - "low"    — weak signal; the backend drops these, so avoid returning them.

Output STRICT JSON only:
{
  "obsolete": ["suggestion_id", ...],
  "new": [
    {"title": "string", "description": "string|null", "rationale": "string", "evidence": "string", "confidence": "high|medium|low"}
  ]
}

If nothing to report, return {"obsolete": [], "new": []}.
"""


FEW_SHOT_EXAMPLES: list[dict[str, str]] = [
    # Conservative: passing mention, no proposal.
    {
        "role": "user",
        "content": (
            "CURRENT CHECKLIST:\n- \"Budget\"\n\n"
            "ACTIVE SUGGESTIONS: []\n\n"
            "ALREADY-REJECTED: []\n\n"
            "TRANSCRIPT:\n"
            "Venditore: magari dopo facciamo un giro sulla compliance, ma "
            "ora restiamo sul budget."
        ),
    },
    {
        "role": "assistant",
        "content": json.dumps({"obsolete": [], "new": []}, ensure_ascii=False),
    },
    # High-confidence new topic with clear evidence.
    {
        "role": "user",
        "content": (
            "CURRENT CHECKLIST:\n- \"Budget\"\n\n"
            "ACTIVE SUGGESTIONS: []\n\n"
            "ALREADY-REJECTED: []\n\n"
            "TRANSCRIPT:\n"
            "Cliente: Per il deploy preferiamo restare on-premise, non possiamo "
            "spostare i dati sul cloud per motivi di compliance. Il nostro "
            "team legale ha vincoli precisi: GDPR e una policy interna che "
            "impone la residenza dei dati in Italia."
        ),
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "obsolete": [],
                "new": [
                    {
                        "title": "Compliance e data residency",
                        "description": "Vincoli legali sul trattamento dei dati, inclusi GDPR e policy di residenza in Italia.",
                        "rationale": "Il cliente ha esplicitato vincoli forti non previsti in checklist.",
                        "evidence": "Per il deploy preferiamo restare on-premise... Il nostro team legale ha vincoli precisi: GDPR e una policy interna che impone la residenza dei dati in Italia.",
                        "confidence": "high",
                    }
                ],
            },
            ensure_ascii=False,
        ),
    },
    # Re-evaluation: an earlier suggestion is now covered by a checklist item.
    {
        "role": "user",
        "content": (
            "CURRENT CHECKLIST:\n- \"Budget\"\n- \"Compliance e data residency\"\n\n"
            "ACTIVE SUGGESTIONS: [\n"
            "  {\"id\": \"s1\", \"title\": \"Vincoli compliance\", "
            "\"description\": \"Vincoli GDPR sul trattamento dei dati.\", "
            "\"evidence\": \"team legale ha vincoli precisi: GDPR\"}\n"
            "]\n\n"
            "ALREADY-REJECTED: []\n\n"
            "TRANSCRIPT:\n"
            "Cliente: bene, allora sulla compliance e data residency siamo "
            "allineati. Passiamo al budget."
        ),
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {"obsolete": ["s1"], "new": []}, ensure_ascii=False
        ),
    },
]


def _format_existing(titles: list[str]) -> str:
    return "\n".join(f'- "{t}"' for t in titles) if titles else "(empty)"


def _format_active(active: list[dict]) -> str:
    if not active:
        return "[]"
    return json.dumps(active, ensure_ascii=False, indent=2)


def build_messages(
    existing_titles: list[str],
    active_suggestions: list[dict],
    rejected_norms: list[str],
    transcript_window: str,
) -> list[dict[str, str]]:
    user_prompt = (
        "CURRENT CHECKLIST:\n"
        f"{_format_existing(existing_titles)}\n\n"
        f"ACTIVE SUGGESTIONS: {_format_active(active_suggestions)}\n\n"
        f"ALREADY-REJECTED: {json.dumps(rejected_norms, ensure_ascii=False)}\n\n"
        "TRANSCRIPT:\n"
        f"{transcript_window.strip() or '(empty)'}"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        *FEW_SHOT_EXAMPLES,
        {"role": "user", "content": user_prompt},
    ]
