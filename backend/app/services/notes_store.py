"""
Database helpers for live notes, shared by the API and the runtime.

Every public function opens its own short-lived session, so async code can
hand it straight to ``asyncio.to_thread``. User edits always win: they take
ownership of what they touch, and ``apply_llm_ops`` re-reads the state before
writing so an LLM call that ran on a stale snapshot cannot overwrite them.
Every writer holds ``NOTES_WRITE_LOCK`` from that read to its commit, so no
user edit can land in between (see ``notes_lock``).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.core.db import SessionLocal
from app.models.note import Author, NoteBlock, NoteSection
from app.models.session import Session as SessionModel
from app.schemas.llm import NoteOp
from app.schemas.notes import BlockPatch, NoteBlockOut, NoteSectionOut
from app.services.note_rules import (
    BlockState,
    NoteChanges,
    NotesState,
    SectionState,
    normalize,
    resolve_llm_ops,
)
from app.services.notes_lock import NOTES_WRITE_LOCK


class SessionEnded(Exception):
    """The session already ended: its notes are frozen."""


def _sections(db: OrmSession, session_id: str) -> list[NoteSection]:
    return list(
        db.scalars(
            select(NoteSection)
            .where(NoteSection.session_id == session_id)
            .order_by(NoteSection.order)
        )
    )


def _blocks(db: OrmSession, session_id: str) -> list[NoteBlock]:
    return list(
        db.scalars(
            select(NoteBlock)
            .where(NoteBlock.session_id == session_id)
            .order_by(NoteBlock.order)
        )
    )


def _state(db: OrmSession, session_id: str) -> NotesState:
    return NotesState(
        sections=[
            SectionState(
                id=s.id,
                title=s.title,
                order=s.order,
                author=s.author,
                previous_titles=tuple(s.previous_titles),
            )
            for s in _sections(db, session_id)
        ],
        blocks=[
            BlockState(
                id=b.id,
                section_id=b.section_id,
                text=b.text,
                order=b.order,
                author=b.author,
                deleted=b.deleted,
            )
            for b in _blocks(db, session_id)
        ],
    )


def _section_out(db: OrmSession, section: NoteSection) -> NoteSectionOut:
    blocks = db.scalars(
        select(NoteBlock)
        .where(NoteBlock.section_id == section.id, NoteBlock.deleted.is_(False))
        .order_by(NoteBlock.order)
    )
    return NoteSectionOut(
        id=section.id,
        title=section.title,
        author=section.author,
        order=section.order,
        blocks=[NoteBlockOut.model_validate(b) for b in blocks],
    )


def _serialize(db: OrmSession, session_id: str) -> list[NoteSectionOut]:
    live: dict[str, list[NoteBlock]] = {}
    for b in _blocks(db, session_id):
        if not b.deleted:
            live.setdefault(b.section_id, []).append(b)
    return [
        NoteSectionOut(
            id=s.id,
            title=s.title,
            author=s.author,
            order=s.order,
            blocks=[NoteBlockOut.model_validate(b) for b in live.get(s.id, [])],
        )
        for s in _sections(db, session_id)
    ]


def load_state(session_id: str) -> NotesState:
    with SessionLocal() as db:
        return _state(db, session_id)


def load_outputs(session_id: str) -> list[NoteSectionOut]:
    with SessionLocal() as db:
        return _serialize(db, session_id)


def load_serialized(session_id: str) -> list[dict[str, Any]]:
    return [s.model_dump(mode="json") for s in load_outputs(session_id)]


# --------------------------------------------------------------------- LLM ops


def apply_llm_ops(
    session_id: str, ops: list[NoteOp], aliases: dict[str, str]
) -> NoteChanges:
    """Resolve and persist the LLM's ops against the current stored state."""
    with NOTES_WRITE_LOCK, SessionLocal() as db:
        sess = db.get(SessionModel, session_id)
        if sess is None or sess.ended_at is not None:
            return NoteChanges(dropped=["session ended: notes are frozen"])
        changes = resolve_llm_ops(_state(db, session_id), ops, aliases)
        section_ids: dict[str, str] = {}
        for ns in changes.new_sections:
            sid = str(uuid.uuid4())
            section_ids[ns.ref] = sid
            db.add(
                NoteSection(
                    id=sid,
                    session_id=session_id,
                    title=ns.title,
                    order=ns.order,
                    author=Author.LLM,
                )
            )
        db.flush()
        for nb in changes.new_blocks:
            db.add(
                NoteBlock(
                    id=str(uuid.uuid4()),
                    session_id=session_id,
                    section_id=section_ids.get(nb.section, nb.section),
                    text=nb.text,
                    order=nb.order,
                    author=Author.LLM,
                )
            )
        for upd in changes.updates:
            block = db.get(NoteBlock, upd.block_id)
            if block is not None:
                block.text = upd.text
        for bid in changes.removals:
            block = db.get(NoteBlock, bid)
            if block is not None:
                db.delete(block)
        db.commit()
        return changes


# -------------------------------------------------------------------- user ops


def _live_session(db: OrmSession, session_id: str) -> None:
    sess = db.get(SessionModel, session_id)
    if sess is None:
        raise LookupError("session not found")
    if sess.ended_at is not None:
        raise SessionEnded(session_id)


def _live_block(db: OrmSession, block_id: str) -> NoteBlock:
    block = db.get(NoteBlock, block_id)
    if block is None or block.deleted:
        raise LookupError("block not found")
    _live_session(db, block.session_id)
    return block


def _section_of(db: OrmSession, section_id: str, session_id: str) -> NoteSection:
    section = db.get(NoteSection, section_id)
    if section is None or section.session_id != session_id:
        raise LookupError("section not found")
    return section


def _renumber(blocks: list[NoteBlock]) -> None:
    for i, b in enumerate(blocks):
        b.order = i


def _live_in_section(db: OrmSession, section_id: str) -> list[NoteBlock]:
    return list(
        db.scalars(
            select(NoteBlock)
            .where(NoteBlock.section_id == section_id, NoteBlock.deleted.is_(False))
            .order_by(NoteBlock.order)
        )
    )


def add_section(session_id: str, title: str) -> NoteSectionOut:
    with NOTES_WRITE_LOCK, SessionLocal() as db:
        _live_session(db, session_id)
        top = db.scalar(
            select(func.max(NoteSection.order)).where(
                NoteSection.session_id == session_id
            )
        )
        section = NoteSection(
            id=str(uuid.uuid4()),
            session_id=session_id,
            title=title,
            order=0 if top is None else top + 1,
            author=Author.USER,
        )
        db.add(section)
        db.commit()
        return _section_out(db, section)


def rename_section(section_id: str, title: str) -> NoteSectionOut:
    with NOTES_WRITE_LOCK, SessionLocal() as db:
        section = db.get(NoteSection, section_id)
        if section is None:
            raise LookupError("section not found")
        _live_session(db, section.session_id)
        if normalize(title) != normalize(section.title):
            # Remembered so the LLM's add_section under the old title maps
            # here instead of recreating it. Reassigned: JSON is not mutable.
            section.previous_titles = [*section.previous_titles, section.title]
        section.title = title
        section.author = Author.USER
        db.commit()
        return _section_out(db, section)


def add_block(session_id: str, section_id: str, text: str) -> NoteBlockOut:
    with NOTES_WRITE_LOCK, SessionLocal() as db:
        _live_session(db, session_id)
        _section_of(db, section_id, session_id)
        top = db.scalar(
            select(func.max(NoteBlock.order)).where(NoteBlock.section_id == section_id)
        )
        block = NoteBlock(
            id=str(uuid.uuid4()),
            session_id=session_id,
            section_id=section_id,
            text=text,
            order=0 if top is None else top + 1,
            author=Author.USER,
        )
        db.add(block)
        db.commit()
        return NoteBlockOut.model_validate(block)


def _tombstone_old_text(db: OrmSession, block: NoteBlock) -> None:
    """Keep the text an edit replaces, so the LLM cannot add it back."""
    key = normalize(block.text)
    tombstones = db.scalars(
        select(NoteBlock.text).where(
            NoteBlock.session_id == block.session_id, NoteBlock.deleted.is_(True)
        )
    )
    if any(normalize(t) == key for t in tombstones):
        return
    db.add(
        NoteBlock(
            id=str(uuid.uuid4()),
            session_id=block.session_id,
            section_id=block.section_id,
            text=block.text,
            order=block.order,
            author=block.author,
            deleted=True,
        )
    )


def patch_block(block_id: str, patch: BlockPatch) -> NoteBlockOut:
    with NOTES_WRITE_LOCK, SessionLocal() as db:
        block = _live_block(db, block_id)
        source_id = block.section_id
        if patch.text is not None:
            if normalize(patch.text) != normalize(block.text):
                _tombstone_old_text(db, block)
            block.text = patch.text
        if patch.section_id is not None or patch.index is not None:
            target_id = patch.section_id or source_id
            _section_of(db, target_id, block.session_id)
            siblings = [b for b in _live_in_section(db, target_id) if b.id != block.id]
            index = len(siblings) if patch.index is None else patch.index
            index = max(0, min(index, len(siblings)))
            block.section_id = target_id
            siblings.insert(index, block)
            _renumber(siblings)
            if target_id != source_id:
                db.flush()
                _renumber(_live_in_section(db, source_id))
        block.author = Author.USER
        db.commit()
        return NoteBlockOut.model_validate(block)


def delete_block(block_id: str) -> None:
    """Tombstone the block (row kept so the LLM cannot re-add its text)."""
    with NOTES_WRITE_LOCK, SessionLocal() as db:
        block = _live_block(db, block_id)
        block.deleted = True
        db.commit()


def session_of_block(block_id: str) -> str | None:
    with SessionLocal() as db:
        block = db.get(NoteBlock, block_id)
        return None if block is None else block.session_id


def session_of_section(section_id: str) -> str | None:
    with SessionLocal() as db:
        section = db.get(NoteSection, section_id)
        return None if section is None else section.session_id
