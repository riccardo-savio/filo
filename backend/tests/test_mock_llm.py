"""Deterministic mock LLM: lets the app run end to end without any model."""

from datetime import date
from typing import Any

import pytest

from app.adapters.factory import make_llm_adapter
from app.adapters.llm import OpenAIChatAdapter
from app.adapters.mock_llm import MockLLMAdapter
from app.core.config import settings
from app.models.note import Author
from app.prompts import corrector, extractor, notes, wiki_page, wiki_plan
from app.prompts.classifier import OpenItemForPrompt, build_messages
from app.prompts.notes import make_aliases
from app.schemas.llm import (
    AddBlockOp,
    parse_classifier,
    parse_notes,
    parse_wiki_page,
    parse_wiki_plan,
)
from app.services.note_rules import BlockState, NotesState, SectionState
from app.services.wiki_files import split_frontmatter


async def _classify(
    items: list[tuple[str, str, str | None]], window: str
) -> dict[str, Any] | None:
    messages = build_messages(
        [OpenItemForPrompt(id=i, title=t, description=d) for i, t, d in items],
        [],
        window,
    )
    return await MockLLMAdapter().chat_json(messages)


async def test_item_whose_keywords_are_said_is_discussed() -> None:
    resp = await _classify(
        [("i1", "Budget e timing", None)],
        "Buongiorno. Parliamo del budget: le tempistiche sono strette.",
    )

    assert resp == {
        "touched_items": [
            {
                "item_id": "i1",
                "level": "discussed",
                "evidence": "Parliamo del budget: le tempistiche sono strette.",
            }
        ]
    }


async def test_matching_ignores_case_and_accents() -> None:
    resp = await _classify(
        [("i1", "Proposta di valore", None)], "La nostra PROPOSTA DI VALORÈ è chiara"
    )

    assert resp is not None
    assert resp["touched_items"][0]["level"] == "discussed"


async def test_partial_keyword_overlap_is_only_a_candidate() -> None:
    resp = await _classify(
        [("i1", "Integrazione CRM e processi commerciali", None)],
        "Il nostro team commerciale lavora su Excel.",
    )

    assert resp is not None
    assert resp["touched_items"] == [
        {
            "item_id": "i1",
            "level": "candidate",
            "evidence": "Il nostro team commerciale lavora su Excel.",
        }
    ]


async def test_unrelated_transcript_touches_nothing() -> None:
    resp = await _classify(
        [("i1", "Budget e timing", "Quanto costa e quando partire")],
        "Oggi piove, ci sentiamo domani.",
    )

    assert resp == {"touched_items": []}


async def test_classifier_output_is_valid_for_the_parser() -> None:
    resp = await _classify([("i1", "Budget e timing", None)], "Il budget è pronto.")

    parsed = parse_classifier(resp)
    assert parsed is not None
    assert [t.item_id for t in parsed.touched_items] == ["i1"]


async def test_corrector_returns_text_unchanged() -> None:
    resp = await MockLLMAdapter().chat_json(
        corrector.build_messages("buongiorno a tutti")
    )

    assert resp == {"cleaned": "buongiorno a tutti"}


async def test_extractor_suggests_nothing() -> None:
    resp = await MockLLMAdapter().chat_json(
        extractor.build_messages([], [], [], "qualsiasi cosa")
    )

    assert resp == {"obsolete": [], "new": []}


async def test_unknown_prompt_returns_none() -> None:
    resp = await MockLLMAdapter().chat_json([{"role": "system", "content": "?"}])

    assert resp is None


def test_factory_picks_adapter_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "llm_provider", "mock")
    assert isinstance(make_llm_adapter(), MockLLMAdapter)

    monkeypatch.setattr(settings, "llm_provider", "openai")
    assert isinstance(make_llm_adapter(), OpenAIChatAdapter)


async def test_evidence_is_the_sentence_with_most_keywords() -> None:
    resp = await _classify(
        [
            (
                "i1",
                "Proposta di valore",
                "Come la nostra offerta risponde ai pain points",
            )
        ],
        "Sono pain point comuni. La proposta di valore e l'offerta sono chiare.",
    )

    assert resp is not None
    assert resp["touched_items"][0]["evidence"] == (
        "La proposta di valore e l'offerta sono chiare."
    )


async def test_evidence_prefers_sentences_naming_the_title() -> None:
    resp = await _classify(
        [
            (
                "i1",
                "Proposta di valore",
                "Come la nostra offerta risponde ai pain points",
            )
        ],
        "Sono pain point comuni. La proposta di valore è chiara.",
    )

    assert resp is not None
    assert resp["touched_items"][0]["evidence"] == "La proposta di valore è chiara."


async def test_evidence_from_unpunctuated_speech_is_a_short_excerpt() -> None:
    # Chrome's speech recognition often emits long runs with no punctuation.
    filler = " ".join(["allora vediamo un attimo"] * 30)
    window = f"{filler} parliamo del budget per il progetto {filler}"

    resp = await _classify([("i1", "Budget", None)], window)

    assert resp is not None
    evidence = resp["touched_items"][0]["evidence"]
    assert len(evidence) <= 200
    assert "budget" in evidence


async def test_notes_mock_adds_new_sentences_once() -> None:
    transcript = (
        "Il go-live è previsto a marzo. Il budget approvato è di centomila euro. "
        "Sì. Servono tre persone per la migrazione."
    )
    existing = "Il budget approvato è di centomila euro"
    state = NotesState(
        sections=[SectionState(id="sec", title="Altro", order=0, author=Author.USER)],
        blocks=[
            BlockState(
                id="blk",
                section_id="sec",
                text=existing,
                order=0,
                author=Author.USER,
                deleted=False,
            )
        ],
    )
    aliases = make_aliases(state)
    mock = MockLLMAdapter()

    resp = await mock.chat_json(notes.build_messages(state, aliases, transcript))

    assert resp is not None
    ops = parse_notes(resp)
    assert ops is not None
    assert [o.op for o in ops] == ["add_section", "add_block", "add_block"]
    texts = [o.text for o in ops if isinstance(o, AddBlockOp)]
    assert texts == [
        "Il go-live è previsto a marzo.",
        "Servono tre persone per la migrazione.",
    ]

    # Second pass with those lines present (one as a section "Appunti").
    state2 = NotesState(
        sections=[SectionState(id="sec", title="Appunti", order=0, author=Author.LLM)],
        blocks=[
            BlockState(
                id=f"b{n}",
                section_id="sec",
                text=t,
                order=n,
                author=Author.LLM,
                deleted=n == 2,
            )
            for n, t in enumerate([*texts, existing])
        ],
    )
    again = await mock.chat_json(
        notes.build_messages(state2, make_aliases(state2), transcript)
    )
    assert again == {"ops": []}


# ------------------------------------------------------------------------- wiki

_LINK = "[[riunioni/2026-03-04-sync-acme]]"


def _plan_messages(index: str) -> list[dict[str, str]]:
    return wiki_plan.build_messages(
        "regole", index, "Sync Acme", date(2026, 3, 4), "- Go-live a maggio", "testo"
    )


def _page_messages(current: str | None) -> list[dict[str, str]]:
    return wiki_page.build_messages(
        "regole",
        "Sync Acme",
        "Riunione",
        _LINK,
        ["Acme"],
        current,
        "- Go-live a maggio\nnota senza elenco\n- Referente Rossi",
        "testo",
    )


async def test_wiki_plan_creates_then_updates_once_indexed() -> None:
    mock = MockLLMAdapter()

    first = await mock.chat_json(_plan_messages("(empty)"))
    second = await mock.chat_json(_plan_messages("- [[sync acme]] — Appunti"))

    assert first == {
        "pages": [{"name": "Sync Acme", "action": "create", "reason": "Riunione"}]
    }
    assert second is not None and second["pages"][0]["action"] == "update"
    assert [p.name for p in parse_wiki_plan(first) or []] == ["Sync Acme"]


async def test_wiki_page_keeps_existing_content_and_is_idempotent() -> None:
    mock = MockLLMAdapter()
    current = "---\ntipo: cliente\n---\n\n# Acme\n\nTesto scritto a mano.\n"

    first = await mock.chat_json(_page_messages(current))
    content = parse_wiki_page(first)
    assert content is not None
    meta, body = split_frontmatter(content)
    assert meta == {"tipo": "tema", "sintesi": f"Appunti da {_LINK}"}
    assert "Testo scritto a mano." in body
    assert f"## 2026-03-04\n- Go-live a maggio ({_LINK})" in body
    assert f"- Referente Rossi ({_LINK})" in body
    assert "nota senza elenco" not in body

    second = await mock.chat_json(_page_messages(content))
    again = parse_wiki_page(second)
    assert again is not None
    assert split_frontmatter(again)[1] == body


async def test_wiki_page_for_a_new_page() -> None:
    resp = await MockLLMAdapter().chat_json(_page_messages(None))

    content = parse_wiki_page(resp)
    assert content is not None
    assert split_frontmatter(content)[1].startswith("## 2026-03-04\n")


def test_factory_passes_timeout_to_the_openai_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "llm_provider", "openai")

    adapter = make_llm_adapter(timeout=5)

    assert isinstance(adapter, OpenAIChatAdapter)
    assert adapter._client.timeout.read == 5
