"""Tolerant parsing of LLM JSON responses: bad entries are dropped one by one."""

from app.schemas.llm import (
    ExtractorDrops,
    TouchedItem,
    parse_classifier,
    parse_corrector,
    parse_extractor,
)

# --------------------------------------------------------------------- classifier


def test_classifier_keeps_valid_entries_and_drops_malformed_ones() -> None:
    parsed = parse_classifier(
        {
            "touched_items": [
                {"item_id": "a", "level": "discussed"},
                {"item_id": 3, "level": "x"},
                "junk",
            ]
        }
    )

    assert parsed is not None
    assert parsed.touched_items == [
        TouchedItem(item_id="a", level="discussed", evidence=None)
    ]


def test_classifier_blank_evidence_becomes_none() -> None:
    parsed = parse_classifier(
        {"touched_items": [{"item_id": "a", "level": "candidate", "evidence": "  "}]}
    )

    assert parsed is not None
    assert parsed.touched_items[0].evidence is None


def test_classifier_non_list_touched_items_is_none() -> None:
    assert parse_classifier({"touched_items": "nope"}) is None


def test_classifier_missing_response_is_none() -> None:
    assert parse_classifier(None) is None


# --------------------------------------------------------------------- extractor


def test_extractor_keeps_only_grounded_confident_suggestions() -> None:
    result = parse_extractor(
        {
            "obsolete": ["s1", 42],
            "new": [
                {
                    "title": " Integrazione CRM ",
                    "description": "Sync contatti",
                    "rationale": "discusso a lungo",
                    "evidence": " usiamo Salesforce ",
                    "confidence": "high",
                },
                {"title": "Pricing", "evidence": "costa troppo", "confidence": "low"},
                {"title": "Onboarding", "confidence": "medium"},
                {"title": "  ", "evidence": "x", "confidence": "high"},
            ],
        }
    )

    assert result is not None
    response, drops = result
    assert response.obsolete == ["s1"]
    assert [s.title for s in response.new] == ["Integrazione CRM"]
    assert response.new[0].evidence == "usiamo Salesforce"
    assert drops == ExtractorDrops(low_confidence=1, invalid=2)


def test_extractor_missing_lists_default_to_empty() -> None:
    result = parse_extractor({})

    assert result is not None
    response, drops = result
    assert response.obsolete == []
    assert response.new == []
    assert drops == ExtractorDrops(low_confidence=0, invalid=0)


def test_extractor_non_list_new_is_none() -> None:
    assert parse_extractor({"new": "nope"}) is None


# --------------------------------------------------------------------- corrector


def test_corrector_blank_cleaned_is_none() -> None:
    assert parse_corrector({"cleaned": "  "}) is None


def test_corrector_returns_cleaned_text() -> None:
    parsed = parse_corrector({"cleaned": "Buongiorno a tutti."})

    assert parsed is not None
    assert parsed.cleaned == "Buongiorno a tutti."


def test_extractor_null_lists_are_treated_as_empty() -> None:
    result = parse_extractor(
        {
            "obsolete": None,
            "new": [{"title": "CRM", "evidence": "usiamo Excel", "confidence": "high"}],
        }
    )

    assert result is not None
    response, _ = result
    assert response.obsolete == []
    assert [s.title for s in response.new] == ["CRM"]


def test_extractor_null_optional_fields_keep_the_suggestion() -> None:
    result = parse_extractor(
        {
            "new": [
                {
                    "title": "CRM",
                    "description": None,
                    "rationale": None,
                    "evidence": "usiamo Excel",
                    "confidence": "medium",
                }
            ]
        }
    )

    assert result is not None
    response, drops = result
    assert len(response.new) == 1
    assert response.new[0].rationale == ""
    assert response.new[0].description is None
    assert drops == ExtractorDrops(low_confidence=0, invalid=0)
