"""Scheduling of wiki ingests, startup recovery and "Annulla aggiornamento".

Ingests run one at a time (one module-level lock, taken lazily per event
loop), each in its own asyncio task, so ending several meetings back to back
never lets two runs write the wiki at once. Reverting takes the same lock.
"""

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path

from app.adapters.factory import make_llm_adapter
from app.adapters.llm import LLMAdapter
from app.core.config import settings
from app.core.db import SessionLocal
from app.models.wiki_run import RunStatus, WikiRun
from app.services.wiki_files import build_index
from app.services.wiki_git import WikiGit, WikiGitError
from app.services.wiki_ingest import load_run, run_ingest, save_run

log = logging.getLogger(__name__)

INTERRUPTED = "interrotto dal riavvio del server"
INDEX_AFTER_REVERT = "Wiki: indice dopo annullamento"

llm_factory: Callable[[], LLMAdapter] = lambda: make_llm_adapter(  # noqa: E731
    timeout=settings.wiki_llm_timeout_s
)

_tasks: set["asyncio.Task[None]"] = set()
# Sessions with a queued/running ingest or a revert in progress. Checked and
# added synchronously (no await in between), so concurrent requests cannot
# both pass the "already in progress" check.
_busy: set[str] = set()


class RunBusy(Exception):
    """An ingest or revert of this session is already in progress."""


def claim_run(session_id: str) -> None:
    if session_id in _busy:
        raise RunBusy("aggiornamento già in corso")
    _busy.add(session_id)


def release_run(session_id: str) -> None:
    _busy.discard(session_id)


_lock_for: tuple[asyncio.AbstractEventLoop, asyncio.Lock] | None = None


def wiki_root() -> Path:
    return Path(settings.wiki_dir).expanduser()


def _get_lock() -> asyncio.Lock:
    """The single ingest lock (re-created if the event loop changed)."""
    global _lock_for
    loop = asyncio.get_running_loop()
    if _lock_for is None or _lock_for[0] is not loop:
        _lock_for = (loop, asyncio.Lock())
    return _lock_for[1]


# ------------------------------------------------------------------ scheduling


async def _job(session_id: str, only_pages: list[str] | None) -> None:
    try:
        await _locked_job(session_id, only_pages)
    finally:
        release_run(session_id)


async def _locked_job(session_id: str, only_pages: list[str] | None) -> None:
    async with _get_lock():
        llm: LLMAdapter | None = None
        try:
            llm = llm_factory()
            await run_ingest(session_id, llm, wiki_root(), only_pages=only_pages)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("wiki ingest of %s could not start", session_id)
            await asyncio.to_thread(
                save_run, session_id, status=RunStatus.FAILED, error=str(exc)
            )
        finally:
            if llm is not None:
                try:
                    await llm.aclose()
                except Exception:
                    log.warning("closing the wiki LLM adapter failed", exc_info=True)


async def schedule_ingest(
    session_id: str, *, only_pages: list[str] | None = None, claimed: bool = False
) -> bool:
    """Mark the run ``pending`` and queue it. False when the wiki is disabled.

    Raises ``RunBusy`` if the session is busy; with ``claimed`` the caller
    already holds the claim (released here on failure, by the job otherwise).
    """
    if not settings.wiki_enabled:
        if claimed:
            release_run(session_id)
        return False
    if not claimed:
        claim_run(session_id)
    try:
        await asyncio.to_thread(
            save_run, session_id, status=RunStatus.PENDING, error=None
        )
    except BaseException:
        release_run(session_id)
        raise
    task = asyncio.create_task(_job(session_id, only_pages))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


async def wait_idle() -> None:
    """Await every scheduled ingest (for tests)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


def recover_interrupted() -> int:
    """Runs left ``pending``/``running`` by a restart become ``failed``."""
    with SessionLocal() as db:
        runs = (
            db.query(WikiRun)
            .filter(WikiRun.status.in_([RunStatus.PENDING, RunStatus.RUNNING]))
            .all()
        )
        for run in runs:
            run.status = RunStatus.FAILED
            run.error = INTERRUPTED
        db.commit()
        return len(runs)


# ---------------------------------------------------------------------- revert


class RevertNotAllowed(Exception):
    """The run is not in a state that can be reverted."""


def can_revert(run: WikiRun) -> bool:
    return (
        run.status == RunStatus.DONE
        and bool(run.wiki_commits)
        and WikiGit(wiki_root()).available()
    )


def _revert_all(session_id: str) -> WikiRun:
    run = load_run(session_id)
    if run is None or not can_revert(run):
        raise RevertNotAllowed("l'aggiornamento non può essere annullato")
    root = wiki_root()
    git = WikiGit(root)
    pending = git.pending_paths()
    if pending:
        git.commit(pending, "Modifiche manuali")

    made: list[str] = []
    try:
        for sha in reversed(run.wiki_commits):
            made.append(git.revert(sha))
    except WikiGitError:
        for revert_sha in reversed(made):  # put the wiki back where it started
            try:
                git.revert(revert_sha)
            except WikiGitError:
                log.exception("could not undo a partial wiki revert")
                break
        raise

    (root / "index.md").write_text(build_index(root / "pagine"), encoding="utf-8")
    git.commit(["index.md"], INDEX_AFTER_REVERT)
    return save_run(session_id, wiki_commits=[], status=RunStatus.REVERTED)


async def revert_run(session_id: str) -> WikiRun:
    """Undo the run's "Wiki:" commits; raises ``WikiGitError`` on a conflict."""
    claim_run(session_id)
    try:
        async with _get_lock():
            return await asyncio.to_thread(_revert_all, session_id)
    finally:
        release_run(session_id)
