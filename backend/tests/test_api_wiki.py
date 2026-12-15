"""Wiki scheduling, REST API, revert and startup recovery."""

import asyncio
import time
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.wiki_run import RunStatus
from app.services import wiki_runner
from app.services.wiki_git import WikiGit, WikiGitError
from app.services.wiki_ingest import load_run, save_run
from tests.fakes import ScriptedLLM
from tests.test_wiki_ingest import _files_in, _git, _page, _plan, _subjects

PLAN_MARK = "CURRENT CONTENT"


def _use_llms(monkeypatch: pytest.MonkeyPatch, *llms: Any) -> list[Any]:
    """Each ingest takes the next LLM; returns the list of ones handed out."""
    queue: Iterator[Any] = iter(llms)
    handed: list[Any] = []

    def factory() -> Any:
        llm = next(queue)
        handed.append(llm)
        return llm

    monkeypatch.setattr(wiki_runner, "llm_factory", factory)
    return handed


def _new_session(client: TestClient, title: str = "Sync Acme") -> str:
    resp = client.post("/api/sessions", json={"title": title, "items": []})
    assert resp.status_code == 200
    return str(resp.json()["id"])


def _wait_done(client: TestClient, sid: str) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        body = client.get(f"/api/sessions/{sid}/wiki").json()
        if body["status"] not in ("pending", "running"):
            return dict(body)
        time.sleep(0.02)
    raise AssertionError("wiki run did not finish")


def _ingest(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    *llm_responses: Any,
    title: str = "Sync Acme",
) -> str:
    _use_llms(monkeypatch, ScriptedLLM(list(llm_responses)))
    sid = _new_session(client, title)
    assert client.post(f"/api/sessions/{sid}/end").status_code == 200
    assert _wait_done(client, sid)["status"] == "done"
    return sid


def test_end_schedules_one_ingest(
    client: TestClient, wiki_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    handed = _use_llms(
        monkeypatch, ScriptedLLM([_plan(("Acme", "create")), _page("Acme")])
    )
    sid = _new_session(client)

    assert client.post(f"/api/sessions/{sid}/end").status_code == 200
    assert client.post(f"/api/sessions/{sid}/end").status_code == 200
    body = _wait_done(client, sid)

    assert len(handed) == 1
    assert body["status"] == "done"
    assert body["meeting_path"].startswith(str(wiki_root / "riunioni"))
    assert body["transcript_path"].startswith(str(wiki_root / "trascrizioni"))
    assert [p["path"] for p in body["pages"]] == [str(wiki_root / "pagine/Acme.md")]
    assert (wiki_root / "pagine/Acme.md").exists()
    assert body["can_revert"] is True and body["can_retry"] is False


async def test_wait_idle_awaits_scheduled_ingest(
    wiki_root: Path, monkeypatch: pytest.MonkeyPatch, session_id: str
) -> None:
    _use_llms(monkeypatch, ScriptedLLM([_plan(("Acme", "create")), _page("Acme")]))

    assert await wiki_runner.schedule_ingest(session_id) is True
    await wiki_runner.wait_idle()

    run = load_run(session_id)
    assert run is not None and run.status == RunStatus.DONE


def test_wiki_disabled_end_does_not_ingest(client: TestClient) -> None:
    sid = _new_session(client)
    assert client.post(f"/api/sessions/{sid}/end").status_code == 200
    assert client.get(f"/api/sessions/{sid}/wiki").status_code == 404


class _TimedLLM:
    """Answers plan/page prompts, recording start and finish of every call."""

    def __init__(self, events: list[str]) -> None:
        self.events = events

    async def chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        self.events.append("start")
        await asyncio.sleep(0.05)
        self.events.append("end")
        if PLAN_MARK in messages[-1]["content"]:
            return _page("Acme")
        return _plan(("Acme", "create"))

    async def aclose(self) -> None:
        pass


def test_two_meetings_ended_back_to_back_run_one_at_a_time(
    client: TestClient, wiki_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    _use_llms(monkeypatch, _TimedLLM(events), _TimedLLM(events))
    first, second = _new_session(client, "Uno"), _new_session(client, "Due")

    client.post(f"/api/sessions/{first}/end")
    client.post(f"/api/sessions/{second}/end")
    assert _wait_done(client, first)["status"] == "done"
    assert _wait_done(client, second)["status"] == "done"

    assert events == ["start", "end"] * (len(events) // 2) and len(events) == 8
    subjects = _subjects(wiki_root)
    assert "Riunione: Uno" in subjects and "Riunione: Due" in subjects
    assert subjects.count("Wiki: Uno") == 1 and subjects.count("Wiki: Due") == 1
    # Each meeting's files sit in its own commit.
    for title in ("Uno", "Due"):
        files = _git(
            wiki_root, "show", "--name-only", "--format=", f":/Riunione: {title}"
        ).split()
        assert len(files) == 2 and all(title.lower() in f for f in files)


def test_retry_rules(
    client: TestClient, wiki_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # failed -> full rerun
    failing = ScriptedLLM([None])
    rerun = ScriptedLLM(
        [_plan(("Acme", "create"), ("Rossi", "create")), _page("Acme"), {}]
    )
    partial = ScriptedLLM([_page("Rossi")])
    _use_llms(monkeypatch, failing, rerun, partial)
    sid = _new_session(client)
    client.post(f"/api/sessions/{sid}/end")
    body = _wait_done(client, sid)
    assert body["status"] == "failed" and body["can_retry"] is True

    resp = client.post(f"/api/sessions/{sid}/wiki/retry")
    assert resp.status_code == 202
    body = _wait_done(client, sid)
    assert body["status"] == "done"
    assert [p["outcome"] for p in body["pages"]] == ["created", "failed"]
    assert body["can_retry"] is True

    # done with a failed page -> only that page, no plan call
    assert client.post(f"/api/sessions/{sid}/wiki/retry").status_code == 202
    body = _wait_done(client, sid)
    assert len(partial.calls) == 1 and PLAN_MARK in partial.calls[0][-1]["content"]
    assert [p["outcome"] for p in body["pages"]] == ["created", "created"]
    assert body["can_retry"] is False

    # done and clean -> 409
    assert client.post(f"/api/sessions/{sid}/wiki/retry").status_code == 409
    assert client.post("/api/sessions/nope/wiki/retry").status_code == 404


def test_revert_keeps_manual_changes(
    client: TestClient, wiki_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = _ingest(
        client,
        monkeypatch,
        _plan(("Acme", "create"), ("Rossi", "create")),
        _page("Acme"),
        _page("Rossi"),
    )
    (wiki_root / "pagine" / "Personale.md").write_text(
        "# Personale\n\n- scritto a mano\n", encoding="utf-8"
    )

    resp = client.post(f"/api/sessions/{sid}/wiki/revert")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "reverted"
    assert body["can_revert"] is False and body["can_retry"] is True
    assert not (wiki_root / "pagine" / "Acme.md").exists()
    assert not (wiki_root / "pagine" / "Rossi.md").exists()
    assert (wiki_root / "pagine" / "Personale.md").exists()
    index = (wiki_root / "index.md").read_text(encoding="utf-8")
    assert "[[Personale]]" in index and "Acme" not in index and "Rossi" not in index
    assert WikiGit(wiki_root).pending_paths() == []
    subjects = _subjects(wiki_root)
    assert subjects[0] == "Wiki: annullato Sync Acme"
    assert "Modifiche manuali" in subjects
    manual = _git(wiki_root, "show", "--name-only", "--format=", ":/Modifiche manuali")
    assert manual.split() == ["pagine/Personale.md"]
    run = load_run(sid)
    assert run is not None and run.wiki_commits == []

    # reverting twice is refused: nothing is left to undo
    assert client.post(f"/api/sessions/{sid}/wiki/revert").status_code == 409


def test_retry_after_revert_reruns_everything(
    client: TestClient, wiki_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = _ingest(client, monkeypatch, _plan(("Acme", "create")), _page("Acme"))
    assert client.post(f"/api/sessions/{sid}/wiki/revert").status_code == 200
    assert not (wiki_root / "pagine" / "Acme.md").exists()

    _use_llms(monkeypatch, ScriptedLLM([_plan(("Acme", "create")), _page("Acme")]))
    assert client.post(f"/api/sessions/{sid}/wiki/retry").status_code == 202
    body = _wait_done(client, sid)

    assert body["status"] == "done"
    assert [p["outcome"] for p in body["pages"]] == ["created"]
    assert (wiki_root / "pagine" / "Acme.md").exists()
    assert body["can_revert"] is True


def test_revert_conflict_is_409_and_run_unchanged(
    client: TestClient, wiki_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = _ingest(
        client,
        monkeypatch,
        _plan(("Acme", "create"), ("Rossi", "create")),
        _page("Acme"),
        _page("Rossi"),
    )
    before = load_run(sid)
    assert before is not None
    # A manual edit of a page Filo created makes reverting its commit conflict.
    acme = wiki_root / "pagine" / "Acme.md"
    acme.write_text(acme.read_text(encoding="utf-8") + "- mia nota\n", encoding="utf-8")

    resp = client.post(f"/api/sessions/{sid}/wiki/revert")

    assert resp.status_code == 409
    assert resp.json()["detail"] == wiki_runner.REVERT_CONFLICT
    after = load_run(sid)
    assert after is not None
    assert after.status == RunStatus.DONE
    assert after.wiki_commits == before.wiki_commits
    # Reverts already made were undone: the wiki is as before, manual edit kept.
    assert "mia nota" in acme.read_text(encoding="utf-8")
    assert (wiki_root / "pagine" / "Rossi.md").exists()
    index = (wiki_root / "index.md").read_text(encoding="utf-8")
    assert "[[Acme]]" in index and "[[Rossi]]" in index
    assert WikiGit(wiki_root).pending_paths() == []
    assert not (wiki_root / ".git" / "REVERT_HEAD").exists()
    assert client.get(f"/api/sessions/{sid}/wiki").json()["can_revert"] is True


def test_revert_older_meeting_keeps_the_later_one(
    client: TestClient, wiki_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _ingest(
        client, monkeypatch, _plan(("Acme", "create")), _page("Acme"), title="Uno"
    )
    second = _ingest(
        client, monkeypatch, _plan(("Rossi", "create")), _page("Rossi"), title="Due"
    )

    resp = client.post(f"/api/sessions/{first}/wiki/revert")

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "reverted"
    assert not (wiki_root / "pagine" / "Acme.md").exists()
    assert (wiki_root / "pagine" / "Rossi.md").exists()
    index = (wiki_root / "index.md").read_text(encoding="utf-8")
    assert "[[Rossi]]" in index and "Acme" not in index
    run = load_run(first)
    assert run is not None and run.meeting_path is not None
    stem = PurePosixPath(run.meeting_path).stem
    log_md = (wiki_root / "log.md").read_text(encoding="utf-8")
    assert log_md.endswith(
        f"- {date.today().isoformat()} — [[riunioni/{stem}]]: aggiornamento annullato\n"
    )
    assert _subjects(wiki_root)[0] == "Wiki: annullato Uno"
    assert _files_in(wiki_root, "HEAD") == {"index.md", "log.md"}
    assert WikiGit(wiki_root).pending_paths() == []
    assert run.wiki_commits == [] and run.status == RunStatus.REVERTED

    # The later meeting can still be undone on its own.
    assert client.get(f"/api/sessions/{second}/wiki").json()["can_revert"] is True
    assert client.post(f"/api/sessions/{second}/wiki/revert").status_code == 200
    assert not (wiki_root / "pagine" / "Rossi.md").exists()


def test_revert_of_a_page_changed_by_a_later_meeting_is_a_readable_409(
    client: TestClient, wiki_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _ingest(
        client, monkeypatch, _plan(("Acme", "create")), _page("Acme"), title="Uno"
    )
    _ingest(
        client,
        monkeypatch,
        _plan(("Acme", "update")),
        _page("Acme", "Fatto nuovo", "Fatto della seconda"),
        title="Due",
    )
    before = load_run(first)
    assert before is not None
    head = _git(wiki_root, "rev-parse", "HEAD")

    resp = client.post(f"/api/sessions/{first}/wiki/revert")

    assert resp.status_code == 409
    assert resp.json()["detail"] == wiki_runner.REVERT_CONFLICT
    assert "Impossibile annullare" in resp.json()["detail"]
    after = load_run(first)
    assert after is not None
    assert (after.status, after.wiki_commits) == (RunStatus.DONE, before.wiki_commits)
    assert _git(wiki_root, "rev-parse", "HEAD") == head
    assert WikiGit(wiki_root).pending_paths() == []
    assert not (wiki_root / ".git" / "REVERT_HEAD").exists()
    text = (wiki_root / "pagine" / "Acme.md").read_text(encoding="utf-8")
    assert "Fatto della seconda" in text


def test_revert_git_failure_keeps_raw_output_out_of_the_answer(
    client: TestClient,
    wiki_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sid = _ingest(client, monkeypatch, _plan(("Acme", "create")), _page("Acme"))

    async def broken(session_id: str) -> Any:
        raise WikiGitError("git commit failed: fatal: index.lock exists")

    monkeypatch.setattr(wiki_runner, "revert_run", broken)
    resp = client.post(f"/api/sessions/{sid}/wiki/revert")

    assert resp.status_code == 409
    assert resp.json()["detail"].startswith("Impossibile annullare")
    assert "index.lock" not in resp.json()["detail"]
    assert "index.lock" in caplog.text


def test_recover_interrupted_marks_failed_and_allows_retry(
    client: TestClient,
    wiki_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    session_id: str,
    session_with_items: Callable[[int], str],
) -> None:
    other = session_with_items(0)
    save_run(session_id, status=RunStatus.RUNNING)
    save_run(other, status=RunStatus.DONE)

    assert wiki_runner.recover_interrupted() == 1

    body = client.get(f"/api/sessions/{session_id}/wiki").json()
    assert body["status"] == "failed"
    assert body["error"] == "interrotto dal riavvio del server"
    assert body["can_retry"] is True
    done = load_run(other)
    assert done is not None and done.status == RunStatus.DONE

    _use_llms(monkeypatch, ScriptedLLM([_plan(("Acme", "create")), _page("Acme")]))
    assert client.post(f"/api/sessions/{session_id}/wiki/retry").status_code == 202
    assert _wait_done(client, session_id)["status"] == "done"


def test_list_runs_empty(client: TestClient) -> None:
    resp = client.get("/api/wiki/runs")
    assert resp.status_code == 200
    assert resp.json() == []


def test_list_runs_reports_status_and_counts(
    client: TestClient,
    session_id: str,
    session_with_items: Callable[[int], str],
) -> None:
    other = session_with_items(0)
    pages = [
        {"name": "A", "outcome": "created"},
        {"name": "B", "outcome": "review"},
        {"name": "C", "outcome": "conflict"},
    ]
    save_run(session_id, status=RunStatus.DONE, pages=pages)
    save_run(other, status=RunStatus.FAILED)

    body = {r["session_id"]: r for r in client.get("/api/wiki/runs").json()}

    assert len(body) == 2
    assert body[session_id] == {
        "session_id": session_id,
        "status": "done",
        "review": 1,
        "failed": 1,
    }
    assert body[other]["status"] == "failed"
    assert body[other]["review"] == 0 and body[other]["failed"] == 0


class _GatedLLM:
    """Answers every call with a page, but only once ``gate`` is set."""

    def __init__(self) -> None:
        self.gate = asyncio.Event()

    async def chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        await self.gate.wait()
        return _page("Rossi")

    async def aclose(self) -> None:
        pass


def _async_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    )


async def test_concurrent_retries_queue_one_job(
    wiki_root: Path, monkeypatch: pytest.MonkeyPatch, session_id: str
) -> None:
    save_run(session_id, status=RunStatus.FAILED, error="x")
    handed = _use_llms(
        monkeypatch,
        ScriptedLLM([_plan(("Acme", "create")), _page("Acme")]),
        ScriptedLLM([_plan(("Acme", "create")), _page("Acme")]),
    )
    async with _async_client() as http:
        url = f"/api/sessions/{session_id}/wiki/retry"
        first, second = await asyncio.gather(http.post(url), http.post(url))
    await wiki_runner.wait_idle()

    assert sorted([first.status_code, second.status_code]) == [202, 409]
    assert len(handed) == 1


async def test_revert_while_retry_is_running_is_409_and_run_kept(
    wiki_root: Path, monkeypatch: pytest.MonkeyPatch, session_id: str
) -> None:
    first = ScriptedLLM(
        [_plan(("Acme", "create"), ("Rossi", "create")), _page("Acme"), {}]
    )
    gated = _GatedLLM()
    _use_llms(monkeypatch, first, gated)
    await wiki_runner.schedule_ingest(session_id)
    await wiki_runner.wait_idle()
    before = load_run(session_id)
    assert (
        before is not None and before.status == RunStatus.DONE and before.wiki_commits
    )

    async with _async_client() as http:
        retry = await http.post(f"/api/sessions/{session_id}/wiki/retry")
        revert = await http.post(f"/api/sessions/{session_id}/wiki/revert")
        gated.gate.set()
        await wiki_runner.wait_idle()

    assert retry.status_code == 202
    assert revert.status_code == 409
    after = load_run(session_id)
    assert after is not None and after.status == RunStatus.DONE
    assert after.wiki_commits[: len(before.wiki_commits)] == before.wiki_commits
    assert (wiki_root / "pagine" / "Rossi.md").exists()


async def test_retry_while_revert_in_progress_is_409_and_run_kept(
    wiki_root: Path, monkeypatch: pytest.MonkeyPatch, session_id: str
) -> None:
    _use_llms(
        monkeypatch,
        ScriptedLLM(
            [_plan(("Acme", "create"), ("Rossi", "create")), _page("Acme"), {}]
        ),
    )
    await wiki_runner.schedule_ingest(session_id)
    await wiki_runner.wait_idle()
    before = load_run(session_id)
    assert before is not None

    wiki_runner.claim_run(session_id)  # what a revert in progress holds
    try:
        async with _async_client() as http:
            resp = await http.post(f"/api/sessions/{session_id}/wiki/retry")
    finally:
        wiki_runner.release_run(session_id)

    assert resp.status_code == 409
    after = load_run(session_id)
    assert after is not None
    assert (after.status, after.wiki_commits, after.pages) == (
        before.status,
        before.wiki_commits,
        before.pages,
    )
