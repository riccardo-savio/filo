import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session as OrmSession

from app.core.db import get_db
from app.models.checklist_item import ChecklistItem, ItemState
from app.models.session import Session as SessionModel
from app.models.template import Template
from app.schemas.checklist import ChecklistItemIn, ChecklistItemOut
from app.schemas.session import SessionCreate, SessionOut
from app.schemas.suggestion import SuggestionOut
from app.schemas.template import TemplateCreate, TemplateOut
from app.services.session_manager import manager

log = logging.getLogger(__name__)

router = APIRouter()


# --------------------------------------------------------------------- sessions


@router.post("/sessions", response_model=SessionOut)
def create_session(
    payload: SessionCreate, db: OrmSession = Depends(get_db)
) -> SessionModel:
    if not payload.items:
        raise HTTPException(status_code=400, detail="session must have at least one item")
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
def list_sessions(db: OrmSession = Depends(get_db)) -> list[SessionModel]:
    return (
        db.query(SessionModel)
        .order_by(SessionModel.created_at.desc())
        .all()
    )


@router.get("/sessions/{session_id}", response_model=SessionOut)
def get_session(session_id: str, db: OrmSession = Depends(get_db)) -> SessionModel:
    sess = db.get(SessionModel, session_id)
    if sess is None:
        raise HTTPException(status_code=404, detail="session not found")
    return sess


@router.post("/sessions/{session_id}/end", response_model=SessionOut)
def end_session(session_id: str, db: OrmSession = Depends(get_db)) -> SessionModel:
    sess = db.get(SessionModel, session_id)
    if sess is None:
        raise HTTPException(status_code=404, detail="session not found")
    # If the WS is still active, the runtime's stop() will set ended_at on
    # disconnect. This endpoint is idempotent and serves as a manual fallback.
    if sess.ended_at is None:
        sess.ended_at = datetime.now(timezone.utc)
        db.commit()
    return sess


# --------------------------------------------------------------------- templates


@router.get("/templates", response_model=list[TemplateOut])
def list_templates(db: OrmSession = Depends(get_db)) -> list[Template]:
    return db.query(Template).order_by(Template.name).all()


@router.get("/templates/{template_id}", response_model=TemplateOut)
def get_template(template_id: str, db: OrmSession = Depends(get_db)) -> Template:
    tpl = db.get(Template, template_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail="template not found")
    return tpl


@router.post("/templates", response_model=TemplateOut)
def create_template(
    payload: TemplateCreate, db: OrmSession = Depends(get_db)
) -> Template:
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
def delete_template(template_id: str, db: OrmSession = Depends(get_db)) -> None:
    tpl = db.get(Template, template_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail="template not found")
    db.delete(tpl)
    db.commit()


# --------------------------------------------------------------------- items


async def _broadcast_live_checklist(session_id: str) -> None:
    rt = manager.current_for(session_id)
    if rt is not None:
        await rt._broadcast_checklist()  # noqa: SLF001 — same package, PoC


@router.post("/sessions/{session_id}/items", response_model=ChecklistItemOut)
async def add_item_live(
    session_id: str,
    payload: ChecklistItemIn,
    db: OrmSession = Depends(get_db),
) -> ChecklistItem:
    """Add a new checklist item to an in-progress (or pre-start) session."""
    sess = db.get(SessionModel, session_id)
    if sess is None:
        raise HTTPException(status_code=404, detail="session not found")
    if sess.ended_at is not None:
        raise HTTPException(status_code=409, detail="session already ended")
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")

    next_order = (
        db.query(func.max(ChecklistItem.order))
        .filter(ChecklistItem.session_id == session_id)
        .scalar()
        or -1
    ) + 1
    item = ChecklistItem(
        id=str(uuid.uuid4()),
        session_id=session_id,
        title=title,
        description=(payload.description or None),
        order=next_order,
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    # If the new item matches an active suggestion, remove it from the pool.
    rt = manager.current_for(session_id)
    if rt is not None:
        rt.suggestions.drop_matching(title)
        await rt.broadcast_suggestions()
    await _broadcast_live_checklist(session_id)
    return item


@router.post("/items/{item_id}/confirm", response_model=ChecklistItemOut)
async def confirm_item(item_id: str, db: OrmSession = Depends(get_db)) -> ChecklistItem:
    item = db.get(ChecklistItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="item not found")
    if item.state != ItemState.CANDIDATE:
        raise HTTPException(
            status_code=409, detail=f"item is {item.state.value}, not candidate"
        )
    item.state = ItemState.DISCUSSED
    db.commit()
    db.refresh(item)
    await _broadcast_live_checklist(item.session_id)
    return item


@router.post("/items/{item_id}/reject", response_model=ChecklistItemOut)
async def reject_item(item_id: str, db: OrmSession = Depends(get_db)) -> ChecklistItem:
    from app.core.config import settings

    item = db.get(ChecklistItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="item not found")
    if item.state != ItemState.CANDIDATE:
        raise HTTPException(
            status_code=409, detail=f"item is {item.state.value}, not candidate"
        )
    item.state = ItemState.OPEN
    item.evidence = None
    item.confidence = None
    item.cooldown_cycles = settings.reject_cooldown_cycles
    db.commit()
    db.refresh(item)
    await _broadcast_live_checklist(item.session_id)
    return item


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
    return [
        SuggestionOut(
            id=s.id,
            title=s.title,
            description=s.description,
            rationale=s.rationale,
            evidence=s.evidence,
            confidence=s.confidence,
        )
        for s in rt.suggestions.list()
    ]


@router.post(
    "/sessions/{session_id}/suggestions/{suggestion_id}/accept",
    response_model=ChecklistItemOut,
)
async def accept_suggestion(
    session_id: str,
    suggestion_id: str,
    db: OrmSession = Depends(get_db),
) -> ChecklistItem:
    """Accept a suggestion → create a real checklist item.

    If the suggestion carries a concrete evidence quote we add the item
    directly in ``discussed`` state (the extractor already grounded it);
    otherwise we add it as ``open`` so the classifier can confirm it on
    the next cycle.
    """
    rt = manager.current_for(session_id)
    if rt is None:
        raise HTTPException(
            status_code=409, detail="session is not active"
        )
    sugg = rt.suggestions.pop(suggestion_id)
    if sugg is None:
        raise HTTPException(status_code=404, detail="suggestion not found")

    next_order = (
        db.query(func.max(ChecklistItem.order))
        .filter(ChecklistItem.session_id == session_id)
        .scalar()
        or -1
    ) + 1
    state = ItemState.DISCUSSED if sugg.evidence else ItemState.OPEN
    item = ChecklistItem(
        id=str(uuid.uuid4()),
        session_id=session_id,
        title=sugg.title,
        description=sugg.description,
        state=state,
        evidence=sugg.evidence,
        order=next_order,
    )
    db.add(item)
    db.commit()
    db.refresh(item)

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
        raise HTTPException(
            status_code=409, detail="session is not active"
        )
    if rt.suggestions.reject(suggestion_id) is None:
        raise HTTPException(status_code=404, detail="suggestion not found")
    await rt.broadcast_suggestions()


# --------------------------------------------------------------------- items (more)


@router.post("/items/{item_id}/toggle", response_model=ChecklistItemOut)
async def toggle_item(item_id: str, db: OrmSession = Depends(get_db)) -> ChecklistItem:
    """
    Manual toggle between open and discussed.
    - open  -> discussed (user marks done by hand)
    - discussed -> open (user un-discusses; becomes re-eligible immediately)
    Candidate state has its own confirm/reject endpoints and is not toggleable.
    """
    item = db.get(ChecklistItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="item not found")
    if item.state == ItemState.OPEN:
        item.state = ItemState.DISCUSSED
    elif item.state == ItemState.DISCUSSED:
        item.state = ItemState.OPEN
        item.evidence = None
        item.confidence = None
        item.cooldown_cycles = 0
    else:
        raise HTTPException(
            status_code=409,
            detail="candidate items must be confirmed or rejected, not toggled",
        )
    db.commit()
    db.refresh(item)
    await _broadcast_live_checklist(item.session_id)
    return item
