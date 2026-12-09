import shutil
import subprocess
from pathlib import Path

import pytest

from app.services.wiki_git import WikiGitError
from app.services.wiki_setup import ensure_wiki


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@t", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _commit_count(root: Path) -> int:
    return len(_git(root, "log", "--oneline").splitlines())


def test_ensure_wiki_creates_skeleton_and_first_commit(wiki_root: Path) -> None:
    ensure_wiki(wiki_root)
    for sub in ("riunioni", "trascrizioni", "pagine"):
        assert (wiki_root / sub).is_dir()
    for name in ("WIKI.md", "index.md", "log.md"):
        assert (wiki_root / name).is_file()
    assert _commit_count(wiki_root) == 1

    (wiki_root / "WIKI.md").write_text("mio", encoding="utf-8")
    git = ensure_wiki(wiki_root)
    assert _commit_count(wiki_root) == 1
    assert (wiki_root / "WIKI.md").read_text(encoding="utf-8") == "mio"
    assert git.pending_paths() == ["WIKI.md"]


def test_pending_paths_lists_user_changes(wiki_root: Path) -> None:
    git = ensure_wiki(wiki_root)
    (wiki_root / "pagine").mkdir(exist_ok=True)
    (wiki_root / "pagine" / "Vecchia.md").write_text("a", encoding="utf-8")
    git.commit(["pagine/Vecchia.md"], "add")
    (wiki_root / "log.md").write_text("# Diario\nmod\n", encoding="utf-8")
    (wiki_root / "pagine" / "Vecchia.md").unlink()
    (wiki_root / "pagine" / "Nome con spazi è.md").write_text("x", encoding="utf-8")
    assert sorted(git.pending_paths()) == sorted(
        ["log.md", "pagine/Vecchia.md", "pagine/Nome con spazi è.md"]
    )


def test_pending_paths_reports_rename_target(wiki_root: Path) -> None:
    git = ensure_wiki(wiki_root)
    _git(wiki_root, "mv", "log.md", "diario.md")
    assert git.pending_paths() == ["diario.md"]


def test_commit_only_named_paths(wiki_root: Path) -> None:
    git = ensure_wiki(wiki_root)
    (wiki_root / "log.md").write_text("# Diario\nuno\n", encoding="utf-8")
    (wiki_root / "index.md").write_text("altro\n", encoding="utf-8")
    sha = git.commit(["log.md"], "msg")
    assert sha is not None and len(sha) == 40
    assert git.pending_paths() == ["index.md"]
    assert git.commit(["log.md"], "again") is None


def test_revert_restores_and_conflict_aborts(wiki_root: Path) -> None:
    git = ensure_wiki(wiki_root)
    log = wiki_root / "log.md"
    log.write_text("# Diario\nuno\n", encoding="utf-8")
    sha1 = git.commit(["log.md"], "one")
    assert sha1
    git.revert(sha1)
    assert log.read_text(encoding="utf-8") == "# Diario\n"

    log.write_text("# Diario\nA\n", encoding="utf-8")
    sha2 = git.commit(["log.md"], "A")
    assert sha2
    log.write_text("# Diario\nB\n", encoding="utf-8")
    assert git.commit(["log.md"], "B")
    with pytest.raises(WikiGitError, match="conflitto"):
        git.revert(sha2)
    assert not (wiki_root / ".git" / "REVERT_HEAD").exists()
    assert git.pending_paths() == []


def test_without_git_files_are_still_created(
    wiki_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    git = ensure_wiki(wiki_root)
    assert (wiki_root / "pagine").is_dir()
    assert (wiki_root / "WIKI.md").is_file()
    assert not git.available()


def test_commits_do_not_need_user_git_config(
    wiki_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    git = ensure_wiki(wiki_root)
    (wiki_root / "log.md").write_text("# Diario\nx\n", encoding="utf-8")
    assert git.commit(["log.md"], "m")
    author = _git(wiki_root, "log", "-1", "--format=%an <%ae>").strip()
    assert author == "Filo <filo@localhost>"
