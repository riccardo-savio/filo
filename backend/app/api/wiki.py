import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException

from app.models.wiki_run import PageOutcome, RunStatus, WikiRun
from app.schemas.wiki import WikiPageOut, WikiRunOut, WikiRunSummaryOut
from app.services import wiki_runner
from app.services.wiki_git import WikiGitError
from app.services.wiki_ingest import list_runs, load_run

log = logging.getLogger(__name__)
router = APIRouter()

_REVERT_GIT_FAILED = (
    "Impossibile annullare: errore di git (dettagli nel log del server)."
)

_BAD_PAGES = {PageOutcome.FAILED, PageOutcome.CONFLICT}


def _failed_pages(run: WikiRun) -> list[str]:
    return [p["name"] for p in run.pages if p.get("outcome") in _BAD_PAGES]


def _can_retry(run: WikiRun) -> bool:
    if run.status in (RunStatus.FAILED, RunStatus.REVERTED):
        return True
    return run.status == RunStatus.DONE and bool(_failed_pages(run))


def _absolute(root: Path, rel: str | None) -> str | None:
    return str(root / rel) if rel else None


def _to_out(run: WikiRun) -> WikiRunOut:
    root = wiki_runner.wiki_root()
    return WikiRunOut(
        status=run.status,
        error=run.error,
        meeting_path=_absolute(root, run.meeting_path),
        transcript_path=_absolute(root, run.transcript_path),
        pages=[
            WikiPageOut(
                name=p["name"],
                action=p.get("action", ""),
                outcome=str(p.get("outcome", "")),
                path=_absolute(root, p.get("path")),
                removed=list(p.get("removed") or []),
                error=p.get("error"),
            )
            for p in run.pages
        ],
        can_retry=_can_retry(run),
        can_revert=wiki_runner.can_revert(run),
    )


async def _require_run(session_id: str) -> WikiRun:
    run = await asyncio.to_thread(load_run, session_id)
    if run is None:
        raise HTTPException(status_code=404, detail="wiki run not found")
    return run


@router.get("/wiki/runs", response_model=list[WikiRunSummaryOut])
async def list_wiki_runs() -> list[WikiRunSummaryOut]:
    runs = await asyncio.to_thread(list_runs)
    return [
        WikiRunSummaryOut(
            session_id=run.session_id,
            status=run.status,
            review=sum(1 for p in run.pages if p.get("outcome") == PageOutcome.REVIEW),
            failed=len(_failed_pages(run)),
        )
        for run in runs
    ]


@router.get("/sessions/{session_id}/wiki", response_model=WikiRunOut)
async def get_wiki_run(session_id: str) -> WikiRunOut:
    return _to_out(await _require_run(session_id))


@router.post("/sessions/{session_id}/wiki/retry", status_code=202)
async def retry_wiki(session_id: str) -> WikiRunOut:
    try:
        wiki_runner.claim_run(session_id)
    except wiki_runner.RunBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        # Read the run only once the claim is held: no revert or other retry
        # can change it between this check and the scheduling.
        run = await _require_run(session_id)
        if run.status in (RunStatus.PENDING, RunStatus.RUNNING):
            raise HTTPException(status_code=409, detail="aggiornamento già in corso")
        if not _can_retry(run):
            raise HTTPException(status_code=409, detail="niente da riprovare")
        only = _failed_pages(run) if run.status == RunStatus.DONE else None
        scheduled = await wiki_runner.schedule_ingest(
            session_id, only_pages=only, claimed=True
        )
    except BaseException:
        wiki_runner.release_run(session_id)  # harmless if already released
        raise
    if not scheduled:
        raise HTTPException(status_code=409, detail="wiki disattivato")
    return _to_out(await _require_run(session_id))


@router.post("/sessions/{session_id}/wiki/revert")
async def revert_wiki(session_id: str) -> WikiRunOut:
    run = await _require_run(session_id)
    if not wiki_runner.can_revert(run):
        raise HTTPException(
            status_code=409, detail="l'aggiornamento non può essere annullato"
        )
    try:
        reverted = await wiki_runner.revert_run(session_id)
    except (
        wiki_runner.RevertNotAllowed,
        wiki_runner.RunBusy,
        wiki_runner.RevertConflict,
    ) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WikiGitError as exc:
        log.warning("wiki revert of %s failed: %s", session_id, exc)
        raise HTTPException(status_code=409, detail=_REVERT_GIT_FAILED) from exc
    return _to_out(reverted)
