import asyncio
from collections.abc import Callable
from typing import TypeVar

from fastapi import APIRouter, HTTPException

from app.schemas.notes import (
    BlockIn,
    BlockPatch,
    NoteBlockOut,
    NoteSectionOut,
    SectionIn,
)
from app.services import notes_store
from app.services.session_manager import manager

router = APIRouter()

T = TypeVar("T")


async def _run(fn: Callable[[], T]) -> T:
    """Run a store call in a worker thread, mapping its errors to HTTP."""
    try:
        return await asyncio.to_thread(fn)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except notes_store.SessionEnded as e:
        raise HTTPException(status_code=409, detail="session already ended") from e


async def _broadcast(session_id: str | None) -> None:
    rt = None if session_id is None else manager.current_for(session_id)
    if rt is not None:
        await rt.broadcast_notes()


def _required(value: str, what: str) -> str:
    value = value.strip()
    if not value:
        raise HTTPException(status_code=400, detail=f"{what} is required")
    return value


@router.get("/sessions/{session_id}/notes", response_model=list[NoteSectionOut])
async def list_notes(session_id: str) -> list[NoteSectionOut]:
    return await asyncio.to_thread(notes_store.load_outputs, session_id)


@router.post("/sessions/{session_id}/notes/sections", response_model=NoteSectionOut)
async def add_section(session_id: str, payload: SectionIn) -> NoteSectionOut:
    title = _required(payload.title, "title")
    out = await _run(lambda: notes_store.add_section(session_id, title))
    await _broadcast(session_id)
    return out


@router.patch("/notes/sections/{section_id}", response_model=NoteSectionOut)
async def rename_section(section_id: str, payload: SectionIn) -> NoteSectionOut:
    title = _required(payload.title, "title")
    out = await _run(lambda: notes_store.rename_section(section_id, title))
    await _broadcast(
        await asyncio.to_thread(notes_store.session_of_section, section_id)
    )
    return out


@router.post("/sessions/{session_id}/notes/blocks", response_model=NoteBlockOut)
async def add_block(session_id: str, payload: BlockIn) -> NoteBlockOut:
    text = _required(payload.text, "text")
    out = await _run(
        lambda: notes_store.add_block(session_id, payload.section_id, text)
    )
    await _broadcast(session_id)
    return out


@router.patch("/notes/blocks/{block_id}", response_model=NoteBlockOut)
async def patch_block(block_id: str, payload: BlockPatch) -> NoteBlockOut:
    if payload.text is not None:
        payload = payload.model_copy(update={"text": _required(payload.text, "text")})
    out = await _run(lambda: notes_store.patch_block(block_id, payload))
    await _broadcast(await asyncio.to_thread(notes_store.session_of_block, block_id))
    return out


@router.delete("/notes/blocks/{block_id}", status_code=204)
async def delete_block(block_id: str) -> None:
    await _run(lambda: notes_store.delete_block(block_id))
    await _broadcast(await asyncio.to_thread(notes_store.session_of_block, block_id))
