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
from typing import Annotated, Any, Literal, TypeVar

from pydantic import BaseModel, Field, TypeAdapter, ValidationError, field_validator

log = logging.getLogger(__name__)

_M = TypeVar("_M", bound=BaseModel)


def _blank_to_none(v: object) -> object:
    if isinstance(v, str) and not v.strip():
        return None
    return v


def _optional_text(v: object) -> object:
    """Optional free text: anything that isn't non-blank text means "absent"."""
    return v if isinstance(v, str) and v.strip() else None


def _text_or_empty(v: object) -> str:
    return v if isinstance(v, str) else ""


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
    # Local models often emit null for optional fields: keep the suggestion.
    _description = field_validator("description", mode="before")(_optional_text)
    _rationale = field_validator("rationale", mode="before")(_text_or_empty)


class ExtractorResponse(BaseModel):
    obsolete: list[str]
    new: list[NewSuggestion]


@dataclass(frozen=True)
class ExtractorDrops:
    """How many proposed suggestions were discarded, for the dev log."""

    low_confidence: int
    invalid: int


# --------------------------------------------------------------------- notes


class AddSectionOp(BaseModel):
    op: Literal["add_section"]
    ref: str
    title: str

    _required = field_validator("ref", "title", mode="before")(_strip_required)


class AddBlockOp(BaseModel):
    op: Literal["add_block"]
    section: str
    text: str

    _required = field_validator("section", "text", mode="before")(_strip_required)


class UpdateBlockOp(BaseModel):
    op: Literal["update_block"]
    block: str
    text: str

    _required = field_validator("block", "text", mode="before")(_strip_required)


class DeleteBlockOp(BaseModel):
    op: Literal["delete_block"]
    block: str

    _required = field_validator("block", mode="before")(_strip_required)


NoteOp = Annotated[
    AddSectionOp | AddBlockOp | UpdateBlockOp | DeleteBlockOp,
    Field(discriminator="op"),
]

_NOTE_OP_ADAPTER: TypeAdapter[NoteOp] = TypeAdapter(NoteOp)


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
    value = raw.get(key)
    if value is None and not required:
        return []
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


def parse_notes(raw: dict[str, Any] | None) -> list[NoteOp] | None:
    if raw is None:
        return None
    ops_raw = _list_field(raw, "ops", required=True)
    if ops_raw is None:
        return None
    ops: list[NoteOp] = []
    for entry in ops_raw:
        try:
            ops.append(_NOTE_OP_ADAPTER.validate_python(entry))
        except ValidationError:
            continue
    return ops


# --------------------------------------------------------------------- wiki


class PlannedPage(BaseModel):
    name: str
    action: Literal["create", "update"]
    reason: str = ""

    _name = field_validator("name", mode="before")(_strip_required)
    _reason = field_validator("reason", mode="before")(_text_or_empty)


def parse_wiki_plan(raw: dict[str, Any] | None) -> list[PlannedPage] | None:
    if raw is None:
        return None
    pages_raw = _list_field(raw, "pages", required=True)
    if pages_raw is None:
        return None
    pages, _ = _valid_entries(pages_raw, PlannedPage)
    return pages


def parse_wiki_page(raw: dict[str, Any] | None) -> str | None:
    if raw is None:
        return None
    content = raw.get("content")
    if not isinstance(content, str) or not content.strip():
        return None
    return content
