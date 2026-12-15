"""End-of-meeting wiki ingest: files, page outcomes, commits and run state."""

import shutil
import subprocess
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.note import Author, NoteBlock, NoteSection
from app.models.session import Session as SessionModel
from app.models.wiki_run import PageOutcome, RunStatus
from app.prompts import wiki_page
from app.services import wiki_ingest
from app.services.wiki_files import split_frontmatter
from app.services.wiki_git import WikiGit, WikiGitError
from app.services.wiki_ingest import load_run, run_ingest
from app.services.wiki_setup import ensure_wiki
from tests.fakes import ScriptedLLM

STEM = "2026-03-04-sync-acme"
MEETING_LINK = f"[[riunioni/{STEM}]]"


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@t", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _subjects(root: Path) -> list[str]:
    return _git(root, "log", "--format=%s").splitlines()


def _shas(root: Path) -> list[str]:
    """Commit SHAs, newest first (aligned with ``_subjects``)."""
    return _git(root, "log", "--format=%H").splitlines()


def _files_in(root: Path, rev: str) -> set[str]:
    return set(_git(root, "show", "--name-only", "--format=", rev).split("\n")) - {""}


def _session(
    db: Session,
    title: str = "Sync Acme",
    notes: dict[str, list[str]] | None = None,
    transcript: str = "Per Acme il go-live resta a marzo.",
) -> str:
    sid = str(uuid.uuid4())
    created = datetime(2026, 3, 4, 10, 0, tzinfo=UTC)
    db.add(
        SessionModel(
            id=sid,
            title=title,
            created_at=created,
            ended_at=created + timedelta(minutes=45, seconds=30),
            transcript=transcript,
        )
    )
    db.flush()
    sections = {"Decisioni": ["Go-live a marzo"]} if notes is None else notes
    for s_order, (section, lines) in enumerate(sections.items()):
        sec_id = str(uuid.uuid4())
        db.add(
            NoteSection(
                id=sec_id,
                session_id=sid,
                title=section,
                order=s_order,
                author=Author.USER,
                previous_titles=[],
            )
        )
        db.flush()
        for b_order, line in enumerate(lines):
            db.add(
                NoteBlock(
                    id=str(uuid.uuid4()),
                    session_id=sid,
                    section_id=sec_id,
                    text=line,
                    order=b_order,
                    author=Author.USER,
                )
            )
    db.commit()
    return sid


def _plan(*pages: tuple[str, str]) -> dict[str, Any]:
    return {"pages": [{"name": n, "action": a, "reason": "Motivo."} for n, a in pages]}


def _page(title: str, *lines: str) -> dict[str, Any]:
    body = "".join(f"- {line}\n" for line in lines or ("Fatto nuovo",))
    return {"content": f"---\ntipo: tema\nsintesi: {title}\n---\n\n# {title}\n\n{body}"}


def _seed_page(root: Path, name: str, text: str) -> None:
    (root / "pagine" / f"{name}.md").write_text(text, encoding="utf-8")
    WikiGit(root).commit([f"pagine/{name}.md"], "seed")


async def test_happy_path_writes_meeting_pages_index_log_and_commits(
    wiki_root: Path, db: Session
) -> None:
    ensure_wiki(wiki_root)
    sid = _session(db)
    llm = ScriptedLLM(
        [
            _plan(("Acme", "create"), ("Rossi", "create")),
            _page("Acme", "Go-live a marzo"),
            _page("Rossi"),
        ]
    )

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    assert run.status == RunStatus.DONE
    assert run.error is None
    assert run.started_at is not None and run.finished_at is not None
    assert run.meeting_path == f"riunioni/{STEM}.md"
    assert run.transcript_path == f"trascrizioni/{STEM}.md"
    assert [(p["name"], p["action"], p["outcome"], p["path"]) for p in run.pages] == [
        ("Acme", "create", PageOutcome.CREATED, "pagine/Acme.md"),
        ("Rossi", "create", PageOutcome.CREATED, "pagine/Rossi.md"),
    ]

    meeting = (wiki_root / run.meeting_path).read_text(encoding="utf-8")
    meta, body = split_frontmatter(meeting)
    assert meta is not None
    assert meta["durata_min"] == 45
    assert meta["trascrizione"] == f"[[trascrizioni/{STEM}]]"
    assert "## Decisioni\n- Go-live a marzo" in body
    transcript = (wiki_root / run.transcript_path).read_text(encoding="utf-8")
    assert "Per Acme il go-live resta a marzo." in transcript

    acme_meta, acme_body = split_frontmatter(
        (wiki_root / "pagine" / "Acme.md").read_text(encoding="utf-8")
    )
    assert acme_meta is not None
    assert MEETING_LINK in acme_meta["fonti"]
    assert "- Go-live a marzo" in acme_body

    index = (wiki_root / "index.md").read_text(encoding="utf-8")
    assert "[[Acme]]" in index and "[[Rossi]]" in index
    log_md = (wiki_root / "log.md").read_text(encoding="utf-8")
    assert (
        f"- {date.today().isoformat()} — {MEETING_LINK}: "
        "2 create, 0 aggiornate, 0 da controllare, 0 non riuscite"
    ) in log_md

    # One commit per written page, then index + log.
    assert _subjects(wiki_root) == [
        "Wiki: Sync Acme",
        "Wiki: Sync Acme — Rossi",
        "Wiki: Sync Acme — Acme",
        "Riunione: Sync Acme",
        "Wiki: struttura iniziale",
    ]
    shas = _shas(wiki_root)
    # Only the page commits are recorded: those are what "Annulla" reverts.
    assert run.wiki_commits == [shas[2], shas[1]]
    assert run.meeting_commit == shas[3]
    assert _files_in(wiki_root, "HEAD~3") == {
        f"riunioni/{STEM}.md",
        f"trascrizioni/{STEM}.md",
    }
    assert _files_in(wiki_root, "HEAD~2") == {"pagine/Acme.md"}
    assert _files_in(wiki_root, "HEAD~1") == {"pagine/Rossi.md"}
    assert _files_in(wiki_root, "HEAD") == {"index.md", "log.md"}
    assert WikiGit(wiki_root).pending_paths() == []

    # The plan sees the notes; a new page gets "(new page)" as current content.
    assert "- Go-live a marzo" in llm.calls[0][-1]["content"]
    assert "CURRENT CONTENT:\n(new page)" in llm.calls[1][-1]["content"]
    assert f"MEETING LINK: {MEETING_LINK}" in llm.calls[1][-1]["content"]


async def test_manual_changes_committed_separately(
    wiki_root: Path, db: Session
) -> None:
    ensure_wiki(wiki_root)
    _seed_page(wiki_root, "Personale", "# Personale\n\n- vecchio\n")
    (wiki_root / "pagine" / "Personale.md").write_text(
        "# Personale\n\n- scritto a mano\n", encoding="utf-8"
    )
    sid = _session(db)
    llm = ScriptedLLM([_plan(("Acme", "create")), _page("Acme")])

    await run_ingest(sid, llm, wiki_root)

    assert _subjects(wiki_root)[:4] == [
        "Wiki: Sync Acme",
        "Wiki: Sync Acme — Acme",
        "Riunione: Sync Acme",
        "Modifiche manuali",
    ]
    assert _files_in(wiki_root, "HEAD~3") == {"pagine/Personale.md"}
    for rev in ("HEAD", "HEAD~1", "HEAD~2"):
        assert "pagine/Personale.md" not in _files_in(wiki_root, rev)


async def test_root_file_with_pathspec_magic_name_does_not_wedge_ingest(
    wiki_root: Path, db: Session
) -> None:
    ensure_wiki(wiki_root)
    for name in (":x.md", "*.md"):
        (wiki_root / name).write_text("mio\n", encoding="utf-8")
    sid = _session(db)

    await run_ingest(
        sid, ScriptedLLM([_plan(("Acme", "create")), _page("Acme")]), wiki_root
    )

    run = load_run(sid)
    assert run is not None and run.status == RunStatus.DONE, run.error
    assert _subjects(wiki_root)[3] == "Modifiche manuali"
    assert _files_in(wiki_root, "HEAD~3") == {":x.md", "*.md"}
    assert WikiGit(wiki_root).pending_paths() == []


async def test_plan_failure_keeps_meeting_committed(
    wiki_root: Path, db: Session
) -> None:
    ensure_wiki(wiki_root)
    sid = _session(db)

    await run_ingest(sid, ScriptedLLM([None]), wiki_root)

    run = load_run(sid)
    assert run is not None
    assert run.status == RunStatus.FAILED
    assert run.error == "piano non valido o LLM non raggiungibile"
    assert run.finished_at is not None
    assert run.wiki_commits == []
    assert _subjects(wiki_root) == ["Riunione: Sync Acme", "Wiki: struttura iniziale"]
    assert _files_in(wiki_root, "HEAD") == {
        f"riunioni/{STEM}.md",
        f"trascrizioni/{STEM}.md",
    }
    assert WikiGit(wiki_root).pending_paths() == []


async def test_page_failure_does_not_stop_others(wiki_root: Path, db: Session) -> None:
    ensure_wiki(wiki_root)
    sid = _session(db)
    llm = ScriptedLLM(
        [_plan(("Acme", "create"), ("Rossi", "create")), _page("Acme"), {}]
    )

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    assert run.status == RunStatus.DONE
    assert [p["outcome"] for p in run.pages] == [
        PageOutcome.CREATED,
        PageOutcome.FAILED,
    ]
    failed = run.pages[1]
    assert failed["path"] is None and failed["error"]
    assert not (wiki_root / "pagine" / "Rossi.md").exists()
    assert "1 create, 0 aggiornate, 0 da controllare, 1 non riuscite" in (
        wiki_root / "log.md"
    ).read_text(encoding="utf-8")


async def test_hostile_page_names(wiki_root: Path, db: Session) -> None:
    ensure_wiki(wiki_root)
    sid = _session(db)
    llm = ScriptedLLM(
        [
            _plan(("../../x", "create"), ("riunioni/y", "create"), ("///", "create")),
            _page("x"),
            _page("y"),
        ]
    )

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    assert [(p["name"], p["outcome"], p["path"]) for p in run.pages] == [
        ("x", PageOutcome.CREATED, "pagine/x.md"),
        ("riunioniy", PageOutcome.CREATED, "pagine/riunioniy.md"),
        ("///", PageOutcome.SKIPPED, None),
    ]
    assert len(llm.calls) == 3  # the skipped page never reaches the LLM
    written = {
        p.relative_to(wiki_root).as_posix()
        for p in wiki_root.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(wiki_root).parts
    }
    assert written == {
        ".gitignore",
        "WIKI.md",
        "index.md",
        "log.md",
        f"riunioni/{STEM}.md",
        f"trascrizioni/{STEM}.md",
        "pagine/x.md",
        "pagine/riunioniy.md",
    }
    assert not (wiki_root.parent / "x.md").exists()


async def test_plan_is_capped_then_deduplicated(
    wiki_root: Path, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "wiki_max_pages_per_ingest", 2)
    ensure_wiki(wiki_root)
    sid = _session(db)
    llm = ScriptedLLM(
        [
            _plan(("Acme", "create"), ("acme", "update"), ("Rossi", "create")),
            _page("Acme"),
        ]
    )

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    assert [p["name"] for p in run.pages] == ["Acme"]
    assert len(llm.calls) == 2
    assert not (wiki_root / "pagine" / "Rossi.md").exists()


async def test_case_variant_updates_existing_page(wiki_root: Path, db: Session) -> None:
    ensure_wiki(wiki_root)
    _seed_page(wiki_root, "Marco Rossi", "# Marco Rossi\n\n- Ruolo: CTO\n")
    sid = _session(db)
    llm = ScriptedLLM(
        [
            _plan(("marco rossi", "create")),
            _page("Marco Rossi", "Ruolo: CTO", "Segue Acme"),
        ]
    )

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    assert [(p["name"], p["action"], p["outcome"], p["path"]) for p in run.pages] == [
        ("Marco Rossi", "update", PageOutcome.UPDATED, "pagine/Marco Rossi.md")
    ]
    assert [p.name for p in (wiki_root / "pagine").iterdir()] == ["Marco Rossi.md"]
    assert "Segue Acme" in (wiki_root / "pagine" / "Marco Rossi.md").read_text(
        encoding="utf-8"
    )
    # The page prompt got the raw current file as CURRENT CONTENT.
    assert (
        "CURRENT CONTENT:\n# Marco Rossi\n\n- Ruolo: CTO\n"
        in (llm.calls[1][-1]["content"])
    )


async def test_removed_line_marks_review(wiki_root: Path, db: Session) -> None:
    ensure_wiki(wiki_root)
    _seed_page(wiki_root, "Acme", "# Acme\n\n- Referente: Rossi\n- Budget: 10k\n")
    sid = _session(db)
    llm = ScriptedLLM(
        [_plan(("Acme", "update")), _page("Acme", "Referente: Rossi", "Go-live")]
    )

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    [page] = run.pages
    assert page["outcome"] == PageOutcome.REVIEW
    assert page["removed"] == ["- Budget: 10k"]
    text = (wiki_root / "pagine" / "Acme.md").read_text(encoding="utf-8")
    assert "- Go-live" in text and "Budget" not in text
    assert "0 create, 0 aggiornate, 1 da controllare, 0 non riuscite" in (
        wiki_root / "log.md"
    ).read_text(encoding="utf-8")


async def test_hand_written_block_at_the_top_is_not_silently_dropped(
    wiki_root: Path, db: Session
) -> None:
    ensure_wiki(wiki_root)
    _seed_page(
        wiki_root, "Acme", "---\nQuesta riga la ho scritta io\n---\nAltro testo\n"
    )
    sid = _session(db)
    llm = ScriptedLLM([_plan(("Acme", "update")), _page("Acme", "Altro testo")])

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    [page] = run.pages
    assert page["outcome"] == PageOutcome.REVIEW
    assert page["removed"] == ["Questa riga la ho scritta io"]


@pytest.mark.parametrize("action", ["create", "update"])
async def test_llm_page_with_broken_frontmatter_is_replaced_by_filo_meta(
    wiki_root: Path, db: Session, action: str
) -> None:
    ensure_wiki(wiki_root)
    if action == "update":
        _seed_page(wiki_root, "Acme", "# Acme\n\n- Vecchio\n")
    sid = _session(db)
    broken = {
        "content": "---\ntipo: cliente\nsintesi: Acme: cliente di logistica\n---\n\n"
        "# Acme\n\n- Vecchio\n- Nuovo\n"
    }
    llm = ScriptedLLM([_plan(("Acme", action)), broken])

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    [page] = run.pages
    assert page["outcome"] in (PageOutcome.CREATED, PageOutcome.UPDATED)
    text = (wiki_root / "pagine" / "Acme.md").read_text(encoding="utf-8")
    meta, body = split_frontmatter(text)
    assert meta is not None
    assert "---" not in body and "tipo:" not in body and "sintesi:" not in body
    assert text.count("---") == 2
    assert "- Nuovo" in body


class _EditingLLM(ScriptedLLM):
    """Simulates the user: ``edits[i]`` runs while the i-th call is in flight."""

    def __init__(
        self,
        responses: list[dict[str, Any] | None],
        edits: dict[int, Callable[[], Any]],
    ) -> None:
        super().__init__(responses)
        self.edits = edits

    async def chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        if edit := self.edits.get(len(self.calls)):
            edit()
        return await super().chat_json(messages)


def _append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(text)


def _added_lines(root: Path, rev: str, path: str | None = None) -> list[str]:
    diff = _git(root, "show", "--format=", rev, "--", *([path] if path else []))
    return [line[1:] for line in diff.splitlines() if line.startswith("+")]


def _filo_commits(root: Path) -> list[str]:
    return [
        sha
        for sha, subject in zip(_shas(root), _subjects(root), strict=True)
        if subject.startswith(("Wiki:", "Riunione:"))
    ]


async def test_concurrent_edit_is_conflict(wiki_root: Path, db: Session) -> None:
    ensure_wiki(wiki_root)
    _seed_page(wiki_root, "Acme", "# Acme\n\n- Referente: Rossi\n")
    page_path = wiki_root / "pagine" / "Acme.md"
    sid = _session(db)
    llm = _EditingLLM(
        [_plan(("Acme", "update")), _page("Acme", "Referente: Rossi", "LLM")],
        {1: lambda: page_path.write_text("# Acme\n\n- modifica utente\n")},
    )

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    assert run.status == RunStatus.DONE
    [page] = run.pages
    assert page["outcome"] == PageOutcome.CONFLICT
    assert page["path"] == "pagine/Acme.md" and page["error"]
    assert page_path.read_text(encoding="utf-8") == "# Acme\n\n- modifica utente\n"
    # The user's edit is committed on its own; no Filo commit touches the page.
    assert _subjects(wiki_root)[:3] == [
        "Wiki: Sync Acme",
        "Modifiche manuali",
        "Riunione: Sync Acme",
    ]
    assert _files_in(wiki_root, "HEAD~1") == {"pagine/Acme.md"}
    for sha in _filo_commits(wiki_root):
        assert "pagine/Acme.md" not in _files_in(wiki_root, sha)
    assert WikiGit(wiki_root).pending_paths() == []
    assert "0 create, 0 aggiornate, 0 da controllare, 1 non riuscite" in (
        wiki_root / "log.md"
    ).read_text(encoding="utf-8")


async def test_page_edited_during_plan_call_is_committed_as_manual(
    wiki_root: Path, db: Session
) -> None:
    ensure_wiki(wiki_root)
    _seed_page(wiki_root, "Acme", "# Acme\n\n- Referente: Rossi\n")
    page_path = wiki_root / "pagine" / "Acme.md"
    sid = _session(db)
    llm = _EditingLLM(
        [
            _plan(("Acme", "update")),
            _page("Acme", "Referente: Rossi", "riga utente", "Go-live"),
        ],
        {0: lambda: _append(page_path, "- riga utente\n")},
    )

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    assert [p["outcome"] for p in run.pages] == [PageOutcome.UPDATED]
    assert _subjects(wiki_root)[:4] == [
        "Wiki: Sync Acme",
        "Wiki: Sync Acme — Acme",
        "Modifiche manuali",
        "Riunione: Sync Acme",
    ]
    assert _files_in(wiki_root, "HEAD~2") == {"pagine/Acme.md"}
    assert "- riga utente" in _added_lines(wiki_root, "HEAD~2", "pagine/Acme.md")
    for sha in _filo_commits(wiki_root):
        assert "- riga utente" not in _added_lines(wiki_root, sha)
    # The page prompt saw the user's line, and the page still has it.
    assert "- riga utente" in llm.calls[1][-1]["content"]
    assert "- riga utente" in page_path.read_text(encoding="utf-8")
    assert WikiGit(wiki_root).pending_paths() == []


async def test_log_edited_during_page_call_is_committed_as_manual(
    wiki_root: Path, db: Session
) -> None:
    ensure_wiki(wiki_root)
    log_path = wiki_root / "log.md"
    sid = _session(db)
    llm = _EditingLLM(
        [_plan(("Acme", "create")), _page("Acme")],
        {1: lambda: _append(log_path, "nota a mano\n")},
    )

    await run_ingest(sid, llm, wiki_root)

    assert _subjects(wiki_root)[:2] == ["Wiki: Sync Acme", "Modifiche manuali"]
    assert _files_in(wiki_root, "HEAD~1") == {"log.md"}
    for sha in _filo_commits(wiki_root):
        assert "nota a mano" not in _added_lines(wiki_root, sha)
    text = log_path.read_text(encoding="utf-8")
    assert "nota a mano" in text and f"{MEETING_LINK}: 1 create" in text
    assert WikiGit(wiki_root).pending_paths() == []


async def test_written_page_edited_later_stays_out_of_filo_commits(
    wiki_root: Path, db: Session
) -> None:
    ensure_wiki(wiki_root)
    acme = wiki_root / "pagine" / "Acme.md"
    sid = _session(db)
    llm = _EditingLLM(
        [_plan(("Acme", "create"), ("Rossi", "create")), _page("Acme"), _page("Rossi")],
        # During the second page's call, the user edits the first (written) page.
        {2: lambda: _append(acme, "- riga utente\n")},
    )

    await run_ingest(sid, llm, wiki_root)

    assert _subjects(wiki_root)[:5] == [
        "Wiki: Sync Acme",
        "Modifiche manuali",
        "Wiki: Sync Acme — Rossi",
        "Wiki: Sync Acme — Acme",
        "Riunione: Sync Acme",
    ]
    assert "- riga utente" not in _added_lines(wiki_root, "HEAD~3")
    assert _files_in(wiki_root, "HEAD~1") == {"pagine/Acme.md"}
    assert "- riga utente" in _added_lines(wiki_root, "HEAD~1")
    for sha in _filo_commits(wiki_root):
        assert "- riga utente" not in _added_lines(wiki_root, sha)
    text = acme.read_text(encoding="utf-8")
    assert "- Fatto nuovo" in text and "- riga utente" in text
    run = load_run(sid)
    assert run is not None
    assert run.wiki_commits == [_shas(wiki_root)[i] for i in (3, 2)]
    assert WikiGit(wiki_root).pending_paths() == []


async def test_failed_page_commit_restores_the_file(
    wiki_root: Path, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ensure_wiki(wiki_root)
    seeded = "# Acme\n\n- Referente: Rossi\n"
    _seed_page(wiki_root, "Acme", seeded)
    real_commit = WikiGit.commit

    def flaky_commit(self: WikiGit, paths: list[str], message: str) -> str | None:
        if "—" in message:  # the per-page commits, e.g. index.lock held
            raise WikiGitError("git commit failed: index.lock exists")
        return real_commit(self, paths, message)

    monkeypatch.setattr(WikiGit, "commit", flaky_commit)
    sid = _session(db)
    llm = ScriptedLLM(
        [
            _plan(("Acme", "update"), ("Rossi", "create")),
            _page("Acme", "Referente: Rossi", "testo di Filo"),
            _page("Rossi", "testo di Filo"),
        ]
    )

    await run_ingest(sid, llm, wiki_root)

    run = load_run(sid)
    assert run is not None
    assert run.status == RunStatus.DONE
    assert [p["outcome"] for p in run.pages] == [PageOutcome.FAILED] * 2
    assert (wiki_root / "pagine" / "Acme.md").read_text(encoding="utf-8") == seeded
    assert not (wiki_root / "pagine" / "Rossi.md").exists()
    assert "Modifiche manuali" not in _subjects(wiki_root)
    for sha in _shas(wiki_root):
        assert "- testo di Filo" not in _added_lines(wiki_root, sha)
    assert _subjects(wiki_root)[0] == "Wiki: Sync Acme"
    assert run.wiki_commits == []
    assert WikiGit(wiki_root).pending_paths() == []


async def test_unrecorded_page_commit_fails_the_run(
    wiki_root: Path, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ensure_wiki(wiki_root)

    def broken_record(*_: Any) -> None:
        raise RuntimeError("database bloccato")

    monkeypatch.setattr(wiki_ingest, "_record_commit", broken_record)
    sid = _session(db)

    await run_ingest(
        sid, ScriptedLLM([_plan(("Acme", "create")), _page("Acme")]), wiki_root
    )

    run = load_run(sid)
    assert run is not None
    assert run.status == RunStatus.FAILED
    page_sha = _shas(wiki_root)[0]
    assert _subjects(wiki_root)[0] == "Wiki: Sync Acme — Acme"
    assert run.error is not None
    assert page_sha[:12] in run.error and "non registrato" in run.error
    assert "database bloccato" in run.error


async def test_same_title_same_day_gets_suffix_and_retry_reuses_path(
    wiki_root: Path, db: Session
) -> None:
    ensure_wiki(wiki_root)
    first = _session(db)
    second = _session(db)

    await run_ingest(first, ScriptedLLM([{"pages": []}]), wiki_root)
    await run_ingest(second, ScriptedLLM([{"pages": []}]), wiki_root)

    run1, run2 = load_run(first), load_run(second)
    assert run1 is not None and run2 is not None
    assert run1.meeting_path == f"riunioni/{STEM}.md"
    assert run2.meeting_path == f"riunioni/{STEM}-2.md"
    assert run2.transcript_path == f"trascrizioni/{STEM}-2.md"
    assert run2.status == RunStatus.DONE and run2.pages == []

    await run_ingest(second, ScriptedLLM([{"pages": []}]), wiki_root)

    rerun = load_run(second)
    assert rerun is not None
    assert rerun.meeting_path == f"riunioni/{STEM}-2.md"
    assert rerun.transcript_path == f"trascrizioni/{STEM}-2.md"
    assert sorted(p.name for p in (wiki_root / "riunioni").iterdir()) == [
        f"{STEM}-2.md",
        f"{STEM}.md",
    ]
    # The meeting files did not change: no new "Riunione:" commit.
    assert _subjects(wiki_root).count("Riunione: Sync Acme") == 2


async def test_only_pages_redoes_listed_pages_and_keeps_others(
    wiki_root: Path, db: Session
) -> None:
    ensure_wiki(wiki_root)
    sid = _session(db)
    await run_ingest(
        sid,
        ScriptedLLM(
            [_plan(("Acme", "create"), ("Rossi", "create")), _page("Acme"), None]
        ),
        wiki_root,
    )
    first = load_run(sid)
    assert first is not None
    kept = first.pages[0]

    llm = ScriptedLLM([_page("Rossi")])
    await run_ingest(sid, llm, wiki_root, only_pages=["Rossi"])

    run = load_run(sid)
    assert run is not None
    assert run.status == RunStatus.DONE
    assert len(llm.calls) == 1  # no plan call
    assert llm.calls[0][0]["content"] == wiki_page.SYSTEM_PROMPT
    assert run.pages[0] == kept
    assert (run.pages[1]["name"], run.pages[1]["outcome"]) == (
        "Rossi",
        PageOutcome.CREATED,
    )
    assert (wiki_root / "pagine" / "Rossi.md").is_file()
    assert _subjects(wiki_root) == [
        "Wiki: Sync Acme",
        "Wiki: Sync Acme — Rossi",
        "Wiki: Sync Acme",
        "Wiki: Sync Acme — Acme",
        "Riunione: Sync Acme",
        "Wiki: struttura iniziale",
    ]
    # Every page commit of the run is kept, oldest first, so all can be undone.
    assert run.wiki_commits == [_shas(wiki_root)[i] for i in (3, 1)]
    assert _files_in(wiki_root, "HEAD~1") == {"pagine/Rossi.md"}
    assert _files_in(wiki_root, "HEAD") == {"index.md", "log.md"}


async def test_without_git_writes_files_and_no_commit(
    wiki_root: Path, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", lambda *_: None)
    sid = _session(db)

    await run_ingest(
        sid, ScriptedLLM([_plan(("Acme", "create")), _page("Acme")]), wiki_root
    )

    run = load_run(sid)
    assert run is not None
    assert run.status == RunStatus.DONE
    assert run.wiki_commits == [] and run.meeting_commit is None
    assert not (wiki_root / ".git").exists()
    assert (wiki_root / "pagine" / "Acme.md").is_file()
    assert (wiki_root / f"riunioni/{STEM}.md").is_file()
    assert "[[Acme]]" in (wiki_root / "index.md").read_text(encoding="utf-8")


async def test_unexpected_error_marks_run_failed(
    wiki_root: Path, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ensure_wiki(wiki_root)
    sid = _session(db)

    def boom(*_: Any) -> str:
        raise RuntimeError("disco pieno")

    monkeypatch.setattr(wiki_ingest, "render_transcript", boom)

    await run_ingest(sid, ScriptedLLM([]), wiki_root)

    run = load_run(sid)
    assert run is not None
    assert run.status == RunStatus.FAILED
    assert run.error is not None and "disco pieno" in run.error
    assert run.finished_at is not None


async def test_unknown_session_marks_run_failed(wiki_root: Path) -> None:
    ensure_wiki(wiki_root)
    await run_ingest("missing", ScriptedLLM([]), wiki_root)

    run = load_run("missing")
    assert run is not None
    assert run.status == RunStatus.FAILED
    assert run.error == "sessione non trovata"
