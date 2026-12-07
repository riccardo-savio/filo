"""
Typed views of the JSON the LLM returns for each prompt.

LLM output is untrusted: the parsers below never raise. A response whose
top-level shape is wrong yields ``None`` (the caller skips the cycle); inside
a valid response, each list entry is validated on its own and invalid
entries are dropped, so one bad item never discards the good ones.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ValidationError, field_validator

log = logging.getLogger(__name__)

_M = TypeVar("_M", bound=BaseModel)


def _blank_to_none(v: object) -> object:
    if isinstance(v, str) and not v.strip():
        return None
    return v


def _strip_required(v: object) -> object:
    if isinstance(v, str):
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
    return v


# --------------------------------------------------------------------- classifier


class TouchedItem(BaseModel):
    item_id: str
    level: Literal["discussed", "candidate"]
    evidence: str | None = None

    _evidence = field_validator("evidence", mode="before")(_blank_to_none)


class ClassifierResponse(BaseModel):
    touched_items: list[TouchedItem]


# --------------------------------------------------------------------- corrector


class CorrectorResponse(BaseModel):
    cleaned: str

    _cleaned = field_validator("cleaned", mode="before")(_strip_required)


# --------------------------------------------------------------------- extractor


class NewSuggestion(BaseModel):
    title: str
    description: str | None = None
    rationale: str = ""
    evidence: str
    confidence: Literal["high", "medium", "low"]

    _required = field_validator("title", "evidence", mode="before")(_strip_required)
    _description = field_validator("description", mode="before")(_blank_to_none)


class ExtractorResponse(BaseModel):
    obsolete: list[str]
    new: list[NewSuggestion]


@dataclass(frozen=True)
class ExtractorDrops:
    """How many proposed suggestions were discarded, for the dev log."""

    low_confidence: int
    invalid: int


# --------------------------------------------------------------------- parsers


def _valid_entries(raw: list[Any], model: type[_M]) -> tuple[list[_M], int]:
    """Validate each entry on its own; return the valid ones and a drop count."""
    valid: list[_M] = []
    dropped = 0
    for entry in raw:
        try:
            valid.append(model.model_validate(entry))
        except ValidationError:
            dropped += 1
    return valid, dropped


def _list_field(raw: dict[str, Any], key: str, *, required: bool) -> list[Any] | None:
    value = raw.get(key, None if required else [])
    if not isinstance(value, list):
        log.warning("llm response field %r is not a list", key)
        return None
    return value


def parse_classifier(raw: dict[str, Any] | None) -> ClassifierResponse | None:
    if raw is None:
        return None
    touched = _list_field(raw, "touched_items", required=True)
    if touched is None:
        return None
    items, _ = _valid_entries(touched, TouchedItem)
    return ClassifierResponse(touched_items=items)


def parse_corrector(raw: dict[str, Any] | None) -> CorrectorResponse | None:
    if raw is None:
        return None
    try:
        return CorrectorResponse.model_validate(raw)
    except ValidationError:
        return None


def parse_extractor(
    raw: dict[str, Any] | None,
) -> tuple[ExtractorResponse, ExtractorDrops] | None:
    if raw is None:
        return None
    obsolete_raw = _list_field(raw, "obsolete", required=False)
    new_raw = _list_field(raw, "new", required=False)
    if obsolete_raw is None or new_raw is None:
        return None

    obsolete = [sid for sid in obsolete_raw if isinstance(sid, str)]
    proposed, invalid = _valid_entries(new_raw, NewSuggestion)
    confident = [s for s in proposed if s.confidence != "low"]
    drops = ExtractorDrops(
        low_confidence=len(proposed) - len(confident), invalid=invalid
    )
    return ExtractorResponse(obsolete=obsolete, new=confident), drops
