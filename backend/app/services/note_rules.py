"""
Ownership rules for live notes (pure, no I/O).

The LLM may only touch what it wrote itself: it can update or delete its own
live blocks, add new blocks, and never resurrect text the user deleted. Every
op it cannot apply under those rules is dropped, never raised.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace

from app.models.note import Author
from app.schemas.llm import (
    AddBlockOp,
    AddSectionOp,
    DeleteBlockOp,
    NoteOp,
    UpdateBlockOp,
)


@dataclass(frozen=True)
class SectionState:
    id: str
    title: str
    order: int
    author: Author
    # Titles the user renamed this section away from.
    previous_titles: tuple[str, ...] = ()


@dataclass(frozen=True)
class BlockState:
    id: str
    section_id: str
    text: str
    order: int
    author: Author
    deleted: bool


@dataclass(frozen=True)
class NotesState:
    sections: list[SectionState]
    blocks: list[BlockState]


@dataclass(frozen=True)
class NewSection:
    ref: str
    title: str
    order: int


@dataclass(frozen=True)
class NewBlock:
    # An existing section id or a NewSection.ref.
    section: str
    text: str
    order: int


@dataclass(frozen=True)
class TextUpdate:
    block_id: str
    text: str


@dataclass
class NoteChanges:
    new_sections: list[NewSection] = field(default_factory=list)
    new_blocks: list[NewBlock] = field(default_factory=list)
    updates: list[TextUpdate] = field(default_factory=list)
    removals: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)

    def empty(self) -> bool:
        return not (
            self.new_sections or self.new_blocks or self.updates or self.removals
        )


def normalize(text: str) -> str:
    """Casefold, strip accents, turn punctuation into spaces, collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    spaced = re.sub(r"[^\w\s]+", " ", stripped)
    return re.sub(r"\s+", " ", spaced).strip()


def resolve_llm_ops(
    state: NotesState, ops: list[NoteOp], aliases: dict[str, str]
) -> NoteChanges:
    """Apply the LLM's ops in order on an evolving copy of ``state``."""
    changes = NoteChanges()
    blocks: dict[str, BlockState] = {b.id: b for b in state.blocks}
    section_titles: dict[str, str] = {s.id: s.title for s in state.sections}
    previous_titles = [(s.id, t) for s in state.sections for t in s.previous_titles]
    next_section_order = max((s.order for s in state.sections), default=-1) + 1
    # next free order per section id / new-section ref
    next_block_order: dict[str, int] = {}
    for b in state.blocks:
        next_block_order[b.section_id] = max(
            next_block_order.get(b.section_id, 0), b.order + 1
        )
    # LLM-side section name -> resolved section id or NewSection.ref
    refs: dict[str, str] = {}
    added_texts: set[str] = set()

    def seen_texts() -> set[str]:
        # Every remaining block, live or tombstoned, plus blocks added so far.
        return {normalize(b.text) for b in blocks.values()} | added_texts

    def block_id(alias: str) -> str:
        return aliases.get(alias, alias)

    def section_target(name: str) -> str | None:
        if name in refs:
            return refs[name]
        target = aliases.get(name, name)
        return target if target in section_titles else None

    for op in ops:
        if isinstance(op, AddSectionOp):
            wanted = normalize(op.title)
            # A current title wins; a title the user renamed away from maps
            # to the renamed section instead of recreating the old one.
            existing = next(
                (
                    sid
                    for sid, t in [*section_titles.items(), *previous_titles]
                    if normalize(t) == wanted
                ),
                None,
            )
            if existing is not None:
                refs[op.ref] = existing
                continue
            if op.ref in refs:
                changes.dropped.append(f"add_section {op.ref!r}: duplicate ref")
                continue
            changes.new_sections.append(
                NewSection(ref=op.ref, title=op.title, order=next_section_order)
            )
            next_section_order += 1
            section_titles[op.ref] = op.title
            refs[op.ref] = op.ref
        elif isinstance(op, AddBlockOp):
            target = section_target(op.section)
            if target is None:
                changes.dropped.append(f"add_block: unknown section {op.section!r}")
                continue
            key = normalize(op.text)
            if not key or key in seen_texts():
                changes.dropped.append(
                    f"add_block: empty, duplicate or deleted text {op.text!r}"
                )
                continue
            order = next_block_order.get(target, 0)
            next_block_order[target] = order + 1
            added_texts.add(key)
            changes.new_blocks.append(
                NewBlock(section=target, text=op.text, order=order)
            )
        elif isinstance(op, UpdateBlockOp):
            bid = block_id(op.block)
            block = blocks.get(bid)
            if block is None or block.deleted or block.author != Author.LLM:
                changes.dropped.append(
                    f"update_block: {op.block!r} is unknown, deleted or user-owned"
                )
                continue
            key = normalize(op.text)
            if not key:
                changes.dropped.append(f"update_block: {op.block!r} text is empty")
                continue
            if key == normalize(block.text):
                changes.dropped.append(f"update_block: {op.block!r} text unchanged")
                continue
            if key in seen_texts():
                changes.dropped.append(
                    f"update_block: {op.block!r} text duplicates another block"
                )
                continue
            blocks[bid] = replace(block, text=op.text)
            changes.updates.append(TextUpdate(block_id=bid, text=op.text))
        elif isinstance(op, DeleteBlockOp):
            bid = block_id(op.block)
            block = blocks.get(bid)
            if block is None or block.deleted or block.author != Author.LLM:
                changes.dropped.append(
                    f"delete_block: {op.block!r} is unknown, deleted or user-owned"
                )
                continue
            blocks[bid] = replace(block, deleted=True)
            changes.removals.append(bid)
    return changes
