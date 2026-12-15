import asyncio
import logging
import uuid
from collections.abc import Callable

from fastapi import APIRouter, HTTPException

from app.core.config import settings
from app.core.db import DbSession, SessionLocal
from app.models.checklist_item import ChecklistItem, ItemState
from app.models.session import Session as SessionModel
from app.models.template import Template
from app.schemas.checklist import ChecklistItemIn, ChecklistItemOut
from app.schemas.session import SessionCreate, SessionOut
from app.schemas.suggestion import SuggestionOut
from app.schemas.template import TemplateCreate, TemplateOut
from app.services import item_transitions as transitions
from app.services.checklist_store import mark_ended, next_item_order
from app.services.item_transitions import (
    InvalidTransition,
    Transition,
    apply_transition,
)
from app.services.session_manager import manager
from app.services.wiki_runner import schedule_ingest

log = logging.getLogger(__name__)

router = APIRouter()


# --------------------------------------------------------------------- sessions


@router.post("/sessions", response_model=SessionOut)
def create_session(payload: SessionCreate, db: DbSession) -> SessionModel:
    session_id = str(uuid.uuid4())
    sess = SessionModel(id=session_id, title=payload.title)
    for idx, it in enumerate(payload.items):
        sess.items.append(
            ChecklistItem(
                id=str(uuid.uuid4()),
                session_id=session_id,
                title=it.title,
                description=it.description,
                order=idx,
            )
        )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return sess


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(db: DbSession) -> list[SessionModel]:
    return db.query(SessionModel).order_by(SessionModel.created_at.desc()).all()


@router.get("/sessions/{session_id}", response_model=SessionOut)
def get_session(session_id: str, db: DbSession) -> SessionModel:
    sess = db.get(SessionModel, session_id)
    if sess is None:
        raise HTTPException(status_code=404, detail="session not found")
    return sess


@router.post("/sessions/{session_id}/end", response_model=SessionOut)
async def end_session(session_id: str) -> SessionOut:
    """Explicitly end a session: the only way a session ends (idempotent)."""
    await manager.stop_session(session_id)
    out, ended_now = await asyncio.to_thread(_end_session_sync, session_id)
    if ended_now:
        await schedule_ingest(session_id)
    return out


def _end_session_sync(session_id: str) -> tuple[SessionOut, bool]:
    with SessionLocal() as db:
        if db.get(SessionModel, session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        ended_now = mark_ended(session_id)
        db.expire_all()
        return SessionOut.model_validate(db.get(SessionModel, session_id)), ended_now


# --------------------------------------------------------------------- templates


@router.get("/templates", response_model=list[TemplateOut])
def list_templates(db: DbSession) -> list[Template]:
    return db.query(Template).order_by(Template.name).all()


@router.get("/templates/{template_id}", response_model=TemplateOut)
def get_template(template_id: str, db: DbSession) -> Template:
    tpl = db.get(Template, template_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail="template not found")
    return tpl


@router.post("/templates", response_model=TemplateOut)
def create_template(payload: TemplateCreate, db: DbSession) -> Template:
    tpl = Template(
        id=str(uuid.uuid4()),
        name=payload.name,
        items=[i.model_dump() for i in payload.items],
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return tpl


@router.delete("/templates/{template_id}", status_code=204)
def delete_template(template_id: str, db: DbSession) -> None:
    tpl = db.get(Template, template_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail="template not found")
    db.delete(tpl)
    db.commit()


# --------------------------------------------------------------------- items


async def _broadcast_live_checklist(session_id: str) -> None:
    rt = manager.current_for(session_id)
    if rt is not None:
        await rt.broadcast_checklist()


# Endpoints below are async because they push WebSocket updates; their DB
# work runs in a worker thread (asyncio.to_thread) so the blocking SQLite I/O
# never stalls the event loop that serves the live session.


def _insert_item(
    session_id: str,
    title: str,
    description: str | None,
    state: ItemState = ItemState.OPEN,
    evidence: str | None = None,
) -> ChecklistItemOut:
    with SessionLocal() as db:
        sess = db.get(SessionModel, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        if sess.ended_at is not None:
            raise HTTPException(status_code=409, detail="session already ended")
        item = ChecklistItem(
            id=str(uuid.uuid4()),
            session_id=session_id,
            title=title,
            description=description,
            state=state,
            evidence=evidence,
            order=next_item_order(db, session_id),
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        return ChecklistItemOut.model_validate(item)


@router.post("/sessions/{session_id}/items", response_model=ChecklistItemOut)
async def add_item_live(session_id: str, payload: ChecklistItemIn) -> ChecklistItemOut:
    """Add a new checklist item to an in-progress (or pre-start) session."""
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")
    item = await asyncio.to_thread(
        _insert_item, session_id, title, payload.description or None
    )

    # If the new item matches an active suggestion, remove it from the pool.
    rt = manager.current_for(session_id)
    if rt is not None:
        rt.suggestions.drop_matching(title)
        await rt.broadcast_suggestions()
    await _broadcast_live_checklist(session_id)
    return item


def _transition_item_sync(
    item_id: str, compute: Callable[[ItemState], Transition]
) -> tuple[str, ChecklistItemOut]:
    with SessionLocal() as db:
        item = db.get(ChecklistItem, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="item not found")
        try:
            transition = compute(item.state)
        except InvalidTransition as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        apply_transition(item, transition)
        db.commit()
        db.refresh(item)
        return item.session_id, ChecklistItemOut.model_validate(item)


async def _transition_item(
    item_id: str, compute: Callable[[ItemState], Transition]
) -> ChecklistItemOut:
    session_id, item = await asyncio.to_thread(_transition_item_sync, item_id, compute)
    await _broadcast_live_checklist(session_id)
    return item


@router.post("/items/{item_id}/confirm", response_model=ChecklistItemOut)
async def confirm_item(item_id: str) -> ChecklistItemOut:
    return await _transition_item(item_id, transitions.confirm)


@router.post("/items/{item_id}/reject", response_model=ChecklistItemOut)
async def reject_item(item_id: str) -> ChecklistItemOut:
    return await _transition_item(
        item_id,
        lambda state: transitions.reject(state, settings.reject_cooldown_cycles),
    )


@router.post("/items/{item_id}/toggle", response_model=ChecklistItemOut)
async def toggle_item(item_id: str) -> ChecklistItemOut:
    """Manual toggle between open and discussed (un-discuss is re-eligible)."""
    return await _transition_item(item_id, transitions.toggle)


# --------------------------------------------------------------------- suggestions


@router.get(
    "/sessions/{session_id}/suggestions",
    response_model=list[SuggestionOut],
)
def list_suggestions(session_id: str) -> list[SuggestionOut]:
    rt = manager.current_for(session_id)
    if rt is None:
        # Session is not live → no suggestions; empty list is fine.
        return []
    return [s.to_out() for s in rt.suggestions.active()]


@router.post(
    "/sessions/{session_id}/suggestions/{suggestion_id}/accept",
    response_model=ChecklistItemOut,
)
async def accept_suggestion(session_id: str, suggestion_id: str) -> ChecklistItemOut:
    """Accept a suggestion → create a real checklist item.

    If the suggestion carries a concrete evidence quote we add the item
    directly in ``discussed`` state (the extractor already grounded it);
    otherwise we add it as ``open`` so the classifier can confirm it on
    the next cycle.
    """
    rt = manager.current_for(session_id)
    if rt is None:
        raise HTTPException(status_code=409, detail="session is not active")
    sugg = rt.suggestions.pop(suggestion_id)
    if sugg is None:
        raise HTTPException(status_code=404, detail="suggestion not found")

    item = await asyncio.to_thread(
        _insert_item,
        session_id,
        sugg.title,
        sugg.description,
        ItemState.DISCUSSED if sugg.evidence else ItemState.OPEN,
        sugg.evidence,
    )
    await rt.broadcast_suggestions()
    await _broadcast_live_checklist(session_id)
    return item


@router.post(
    "/sessions/{session_id}/suggestions/{suggestion_id}/reject",
    status_code=204,
)
async def reject_suggestion(session_id: str, suggestion_id: str) -> None:
    rt = manager.current_for(session_id)
    if rt is None:
        raise HTTPException(status_code=409, detail="session is not active")
    if rt.suggestions.reject(suggestion_id) is None:
        raise HTTPException(status_code=404, detail="suggestion not found")
    await rt.broadcast_suggestions()
