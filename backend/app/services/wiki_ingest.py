"""End-of-meeting wiki ingest: one attempt of the pipeline for one session.

Steps, each a small function below: (a) commit the user's manual changes,
(b) write and commit the meeting files, plan the pages, write and commit each
page on its own, (c) rewrite the index and log and commit them, then record
the outcome in ``wiki_runs``. Only the page commits are listed in
``wiki_runs.wiki_commits``: they are what "Annulla aggiornamento" reverts (the
index and log are rebuilt afterwards instead, so reverting an older meeting
does not conflict with a later one). Before Filo reads or rewrites a file,
pending user edits to it are committed as "Modifiche manuali", so no Filo
commit ever holds a user edit.
Filesystem, git and database work runs in threads; LLM calls are awaited
directly. LLM output is untrusted: page names are sanitized and never leave
``pagine/``.
"""

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import select

from app.adapters.llm import LLMAdapter
from app.core.config import settings
from app.core.db import SessionLocal
from app.models.session import Session as SessionModel
from app.models.wiki_run import PageOutcome, RunStatus, WikiRun
from app.prompts import wiki_page, wiki_plan
from app.schemas.llm import parse_wiki_page, parse_wiki_plan
from app.services import notes_store
from app.services.wiki_files import (
    MeetingNote,
    build_index,
    join_frontmatter,
    normalize_page_meta,
    removed_lines,
    render_meeting,
    render_transcript,
    resolve_page_path,
    slugify,
    split_frontmatter,
    split_llm_page,
    truncate_transcript,
)
from app.services.wiki_git import WikiGit, WikiGitError
from app.services.wiki_setup import ensure_wiki

log = logging.getLogger(__name__)

PLAN_FAILED = "piano non valido o LLM non raggiungibile"
_UNSAFE_NAME = "nome di pagina non valido"
_BAD_PAGE = "risposta dell'LLM non valida o non raggiungibile"
_EMPTY_PAGE = "contenuto vuoto"
_CONFLICT = "pagina modificata durante l'aggiornamento: non sovrascritta"


# ------------------------------------------------------------------ run state


def load_run(session_id: str) -> WikiRun | None:
    with SessionLocal() as db:
        return db.get(WikiRun, session_id)


def list_runs() -> list[WikiRun]:
    with SessionLocal() as db:
        return list(db.scalars(select(WikiRun)))


def save_run(session_id: str, **fields: Any) -> WikiRun:
    """Create the session's run if missing, then set ``fields`` on it."""
    with SessionLocal() as db:
        run = db.get(WikiRun, session_id)
        if run is None:
            run = WikiRun(session_id=session_id, status=RunStatus.PENDING, pages=[])
            db.add(run)
        for key, value in fields.items():
            setattr(run, key, value)
        db.commit()
        db.refresh(run)
        return run


def _record_commit(session_id: str, sha: str | None) -> None:
    """Append a page commit to the run right away, so it is never lost."""
    if sha is None:
        return
    with SessionLocal() as db:
        run = db.get(WikiRun, session_id)
        if run is not None:
            run.wiki_commits = [*run.wiki_commits, sha]
            db.commit()


class _UnrecordedCommitError(Exception):
    """A page commit was made but could not be added to ``wiki_commits``."""


def _record_or_raise(ctx: "_Ingest", sha: str | None, message: str) -> None:
    try:
        _record_commit(ctx.session_id, sha)
    except Exception as exc:
        raise _UnrecordedCommitError(
            f"commit {(sha or '')[:12]} ({message}) non registrato: {exc}"
        ) from exc


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- the meeting


@dataclass(frozen=True)
class _Meeting:
    title: str
    day: date
    duration_min: int
    transcript: str
    notes: list[MeetingNote]


def _as_utc(moment: datetime) -> datetime:
    # SQLite hands timezone-aware columns back naive; they are stored in UTC.
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _load_meeting(session_id: str) -> _Meeting | None:
    with SessionLocal() as db:
        sess = db.get(SessionModel, session_id)
        if sess is None:
            return None
        created = _as_utc(sess.created_at)
        ended = _as_utc(sess.ended_at) if sess.ended_at else _now()
        title, transcript = sess.title, sess.transcript
    notes = [
        MeetingNote(section.title, [block.text for block in section.blocks])
        for section in notes_store.load_outputs(session_id)
        if section.blocks
    ]
    return _Meeting(
        title=title,
        day=created.astimezone().date(),
        duration_min=max(0, int((ended - created).total_seconds() // 60)),
        transcript=transcript,
        notes=notes,
    )


# ------------------------------------------------- step 1: manual changes (a)


def _commit_manual(git: WikiGit | None, only: list[str] | None = None) -> None:
    """Commit the user's uncommitted changes (all, or those among ``only``).

    Run before Filo touches a file, so a user edit never lands in a Filo
    commit (and is never undone by "Annulla aggiornamento").
    """
    if git is None:
        return
    pending = git.pending_paths()
    dirty = pending if only is None else [p for p in pending if p in only]
    if dirty:
        git.commit(dirty, "Modifiche manuali")


def _open_wiki(root: Path) -> WikiGit | None:
    """Ensure the wiki exists; commit pending user changes. None without git."""
    git = ensure_wiki(root)
    if not git.available():
        return None
    _commit_manual(git)
    return git


# ------------------------------------------------- step 2: meeting files (b)


def _meeting_paths(root: Path, meeting: _Meeting, run: WikiRun) -> tuple[str, str]:
    if run.meeting_path:
        stem = PurePosixPath(run.meeting_path).stem
        return run.meeting_path, run.transcript_path or f"trascrizioni/{stem}.md"
    base = f"{meeting.day.isoformat()}-{slugify(meeting.title)}"
    n = 1
    while True:
        stem = base if n == 1 else f"{base}-{n}"
        meeting_rel, transcript_rel = f"riunioni/{stem}.md", f"trascrizioni/{stem}.md"
        if not (root / meeting_rel).exists() and not (root / transcript_rel).exists():
            return meeting_rel, transcript_rel
        n += 1


def _write_meeting(
    root: Path,
    git: WikiGit | None,
    meeting: _Meeting,
    meeting_rel: str,
    transcript_rel: str,
) -> tuple[str, str | None]:
    """Write both meeting files; return the meeting body and the commit sha."""
    transcript_link = f"[[trascrizioni/{PurePosixPath(transcript_rel).stem}]]"
    text = render_meeting(
        meeting.title, meeting.day, meeting.duration_min, meeting.notes, transcript_link
    )
    transcript = render_transcript(meeting.title, meeting.day, meeting.transcript)
    for rel, content in ((meeting_rel, text), (transcript_rel, transcript)):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(content, encoding="utf-8")
    sha = None
    if git is not None:
        sha = git.commit([meeting_rel, transcript_rel], f"Riunione: {meeting.title}")
    return split_frontmatter(text)[1], sha


# ---------------------------------------------------------- step 3: the plan


@dataclass(frozen=True)
class _Ingest:
    session_id: str
    root: Path
    git: WikiGit | None
    meeting: _Meeting
    stem: str
    rules: str
    notes_md: str
    transcript: str

    @property
    def pages_dir(self) -> Path:
        return self.root / "pagine"

    @property
    def meeting_link(self) -> str:
        return f"[[riunioni/{self.stem}]]"


@dataclass(frozen=True)
class _Target:
    requested: str  # the name as planned (or as listed in only_pages)
    action: str
    reason: str
    path: Path | None  # None: the name is unusable


async def _ask(
    llm: LLMAdapter, messages: list[dict[str, str]]
) -> dict[str, Any] | None:
    try:
        return await llm.chat_json(list(messages))
    except Exception:
        log.warning("wiki LLM call failed", exc_info=True)
        return None


def _resolve_targets(
    pages_dir: Path, planned: list[tuple[str, str, str]]
) -> list[_Target]:
    targets: list[_Target] = []
    seen: set[str] = set()
    for name, action, reason in planned[: settings.wiki_max_pages_per_ingest]:
        path = resolve_page_path(pages_dir, name)
        key = path.name.casefold() if path else f"\0{name}"
        if key not in seen:
            seen.add(key)
            targets.append(_Target(name, action, reason, path))
    return targets


async def _plan(
    ctx: _Ingest, llm: LLMAdapter, only_pages: list[str] | None
) -> list[_Target] | None:
    if only_pages is not None:
        planned = [(name, "update", "") for name in only_pages]
    else:
        index = await asyncio.to_thread(build_index, ctx.pages_dir)
        messages = wiki_plan.build_messages(
            ctx.rules,
            index,
            ctx.meeting.title,
            ctx.meeting.day,
            ctx.notes_md,
            ctx.transcript,
        )
        plan = parse_wiki_plan(await _ask(llm, messages))
        if plan is None:
            return None
        planned = [(p.name, p.action, p.reason) for p in plan]
    return await asyncio.to_thread(_resolve_targets, ctx.pages_dir, planned)


# ---------------------------------------------------------- step 4: the pages


def _read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _sha256(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


def _read_page(
    git: WikiGit | None, path: Path, rel: str
) -> tuple[bytes | None, list[str]]:
    """The page's current bytes (None if missing) and all existing page names.

    User edits made since step (a) are committed first: from here on, the
    hash check guards the page.
    """
    _commit_manual(git, [rel])
    names = sorted(p.stem for p in path.parent.glob("*.md"))
    return _read_bytes(path), names


def _write_page(ctx: _Ingest, path: Path, original: bytes | None, text: str) -> bool:
    """Write and commit the page unless it changed since it was read.

    Committing right away keeps later user edits to it out of Filo's commits.
    If the commit fails, the page is put back as it was, so Filo's text is
    never left behind for a "Modifiche manuali" commit.
    """
    if _sha256(_read_bytes(path)) != _sha256(original):
        return False
    path.write_text(text, encoding="utf-8")
    if ctx.git is None:
        return True
    message = f"Wiki: {ctx.meeting.title} — {path.stem}"
    try:
        sha = ctx.git.commit([f"pagine/{path.name}"], message)
    except Exception:
        _restore(path, original, text)
        raise
    _record_or_raise(ctx, sha, message)
    return True


def _restore(path: Path, original: bytes | None, written: str) -> None:
    if _read_bytes(path) != written.encode("utf-8"):
        return  # changed again meanwhile: that is the user's, leave it
    if original is None:
        path.unlink(missing_ok=True)
    else:
        path.write_bytes(original)


def _entry(
    name: str,
    action: str,
    outcome: PageOutcome,
    path: str | None,
    error: str | None = None,
    *,
    removed: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "action": action,
        "outcome": outcome,
        "path": path,
        "removed": removed or [],
        "error": error,
    }


async def _ingest_page(
    ctx: _Ingest, llm: LLMAdapter, target: _Target
) -> dict[str, Any]:
    if target.path is None:
        skipped = PageOutcome.SKIPPED
        return _entry(target.requested, target.action, skipped, None, _UNSAFE_NAME)
    path, name, rel = target.path, target.path.stem, f"pagine/{target.path.name}"
    original, existing = await asyncio.to_thread(_read_page, ctx.git, path, rel)
    current = None if original is None else original.decode("utf-8", "replace")
    action = "create" if current is None else "update"
    rel_if_exists = None if current is None else rel
    messages = wiki_page.build_messages(
        ctx.rules,
        name,
        target.reason,
        ctx.meeting_link,
        existing,
        current,
        ctx.notes_md,
        ctx.transcript,
    )
    content = parse_wiki_page(await _ask(llm, messages))
    if content is None:
        return _entry(name, action, PageOutcome.FAILED, rel_if_exists, _BAD_PAGE)
    meta, body = split_llm_page(content)
    if not body.strip():
        return _entry(name, action, PageOutcome.SKIPPED, rel_if_exists, _EMPTY_PAGE)
    body = body if body.endswith("\n") else body + "\n"
    meta = normalize_page_meta(meta, body, ctx.meeting_link, date.today())
    text = join_frontmatter(meta, body)
    if not await asyncio.to_thread(_write_page, ctx, path, original, text):
        return _entry(name, action, PageOutcome.CONFLICT, rel, _CONFLICT)
    if current is None:
        return _entry(name, action, PageOutcome.CREATED, rel)
    # An unusable frontmatter stays in the body, so its lines are compared too.
    removed = removed_lines(split_frontmatter(current)[1], body)
    outcome = PageOutcome.REVIEW if removed else PageOutcome.UPDATED
    return _entry(name, action, outcome, rel, removed=removed)


async def _ingest_pages(
    ctx: _Ingest, llm: LLMAdapter, targets: list[_Target]
) -> list[tuple[str, dict[str, Any]]]:
    """Each page's entry, keyed by its requested name. One failure stops nothing."""
    results: list[tuple[str, dict[str, Any]]] = []
    for target in targets:
        try:
            entry = await _ingest_page(ctx, llm, target)
        except _UnrecordedCommitError:
            raise  # the page is committed: only the run can report this
        except Exception as exc:
            log.warning("wiki page %r failed", target.requested, exc_info=True)
            failed = PageOutcome.FAILED
            entry = _entry(target.requested, target.action, failed, None, str(exc))
        results.append((target.requested, entry))
    return results


# --------------------------------------------------- step 5: index + log (c)


def _log_line(stem: str, entries: list[dict[str, Any]]) -> str:
    def count(*outcomes: PageOutcome) -> int:
        return sum(1 for e in entries if e["outcome"] in outcomes)

    return (
        f"- {date.today().isoformat()} — [[riunioni/{stem}]]: "
        f"{count(PageOutcome.CREATED)} create, "
        f"{count(PageOutcome.UPDATED)} aggiornate, "
        f"{count(PageOutcome.REVIEW)} da controllare, "
        f"{count(PageOutcome.FAILED, PageOutcome.CONFLICT)} non riuscite\n"
    )


def write_index_and_log(root: Path, log_line: str) -> None:
    """Rebuild ``index.md`` from the pages and append ``log_line`` to ``log.md``."""
    (root / "index.md").write_text(build_index(root / "pagine"), encoding="utf-8")
    log_path = root / "log.md"
    previous = (
        log_path.read_text(encoding="utf-8") if log_path.exists() else "# Diario\n"
    )
    if previous and not previous.endswith("\n"):
        previous += "\n"
    log_path.write_text(previous + log_line, encoding="utf-8")


def _finish_wiki(ctx: _Ingest, entries: list[dict[str, Any]]) -> None:
    # Filo's page writes are committed already: anything pending is the user's.
    _commit_manual(ctx.git)
    write_index_and_log(ctx.root, _log_line(ctx.stem, entries))
    if ctx.git is not None:
        # Not recorded: a revert rebuilds the index and appends to the log.
        ctx.git.commit(["index.md", "log.md"], f"Wiki: {ctx.meeting.title}")


# ----------------------------------------------------------------- the attempt


def _merge_pages(
    previous: list[dict[str, Any]], results: list[tuple[str, dict[str, Any]]]
) -> list[dict[str, Any]]:
    redone = dict(results)
    merged = [redone.pop(page["name"], page) for page in previous]
    return merged + list(redone.values())


def _read_rules(root: Path) -> str:
    path = root / "WIKI.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""


async def _fail(session_id: str, error: str) -> None:
    try:
        await asyncio.to_thread(
            save_run,
            session_id,
            status=RunStatus.FAILED,
            error=error,
            finished_at=_now(),
        )
    except Exception:
        log.exception("could not record the failed wiki run of %s", session_id)


async def _attempt(
    session_id: str, llm: LLMAdapter, root: Path, only_pages: list[str] | None
) -> None:
    start: dict[str, Any] = {
        "status": RunStatus.RUNNING,
        "started_at": _now(),
        "finished_at": None,
        "error": None,
    }
    if only_pages is None:
        start["pages"] = []
    run = await asyncio.to_thread(save_run, session_id, **start)
    meeting = await asyncio.to_thread(_load_meeting, session_id)
    if meeting is None:
        await _fail(session_id, "sessione non trovata")
        return

    git = await asyncio.to_thread(_open_wiki, root)
    meeting_rel, transcript_rel = await asyncio.to_thread(
        _meeting_paths, root, meeting, run
    )
    # Persist the paths first, so a retry reuses them instead of a new suffix.
    run = await asyncio.to_thread(
        save_run, session_id, meeting_path=meeting_rel, transcript_path=transcript_rel
    )
    notes_md, meeting_sha = await asyncio.to_thread(
        _write_meeting, root, git, meeting, meeting_rel, transcript_rel
    )
    if meeting_sha is not None:
        await asyncio.to_thread(save_run, session_id, meeting_commit=meeting_sha)

    ctx = _Ingest(
        session_id=session_id,
        root=root,
        git=git,
        meeting=meeting,
        stem=PurePosixPath(meeting_rel).stem,
        rules=await asyncio.to_thread(_read_rules, root),
        notes_md=notes_md,
        transcript=truncate_transcript(
            meeting.transcript, settings.wiki_transcript_max_chars
        ),
    )
    targets = await _plan(ctx, llm, only_pages)
    if targets is None:
        await _fail(session_id, PLAN_FAILED)
        return
    results = await _ingest_pages(ctx, llm, targets)
    entries = [entry for _, entry in results]
    await asyncio.to_thread(_finish_wiki, ctx, entries)

    done: dict[str, Any] = {
        "status": RunStatus.DONE,
        "pages": entries if only_pages is None else _merge_pages(run.pages, results),
        "finished_at": _now(),
    }
    await asyncio.to_thread(save_run, session_id, **done)


async def run_ingest(
    session_id: str,
    llm: LLMAdapter,
    root: Path,
    *,
    only_pages: list[str] | None = None,
) -> None:
    """Run one ingest attempt. Never raises: any error marks the run failed.

    With ``only_pages`` the plan is skipped: those pages are redone and their
    entries replace the matching ones in the run, the others are kept.
    Cancellation marks the run failed and is then propagated.
    """
    try:
        await _attempt(session_id, llm, root, only_pages)
    except asyncio.CancelledError:
        await _fail(session_id, "aggiornamento interrotto")
        raise
    except WikiGitError as exc:
        log.warning("wiki ingest of %s: git failed: %s", session_id, exc)
        await _fail(session_id, f"errore git: {exc}")
    except Exception as exc:
        log.exception("wiki ingest of %s failed", session_id)
        await _fail(session_id, f"errore imprevisto: {exc}")
