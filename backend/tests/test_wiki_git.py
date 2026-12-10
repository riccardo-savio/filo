import shutil
import subprocess
from pathlib import Path

import pytest

from app.services import wiki_git
from app.services.wiki_git import WikiGit, WikiGitError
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


def test_ensure_wiki_ignores_obsidian_ui_state(wiki_root: Path) -> None:
    git = ensure_wiki(wiki_root)
    gitignore = (wiki_root / ".gitignore").read_text(encoding="utf-8")
    assert ".obsidian/workspace*.json" in gitignore.splitlines()
    assert ".trash/" in gitignore.splitlines()
    assert ".gitignore" in _git(wiki_root, "show", "--name-only", "--format=", "HEAD")
    (wiki_root / ".obsidian").mkdir()
    (wiki_root / ".obsidian" / "workspace.json").write_text("{}", encoding="utf-8")
    (wiki_root / ".obsidian" / "app.json").write_text("{}", encoding="utf-8")
    (wiki_root / ".trash").mkdir()
    (wiki_root / ".trash" / "Vecchia.md").write_text("x", encoding="utf-8")
    assert git.pending_paths() == [".obsidian/app.json"]


def test_ensure_wiki_adds_gitignore_to_an_existing_repo(wiki_root: Path) -> None:
    wiki_root.mkdir(parents=True, exist_ok=True)
    _git(wiki_root, "init")
    (wiki_root / "mio.md").write_text("x", encoding="utf-8")
    _git(wiki_root, "add", "mio.md")
    _git(wiki_root, "commit", "-m", "mio")

    ensure_wiki(wiki_root)

    assert _git(wiki_root, "log", "-1", "--format=%s").strip() == "Wiki: .gitignore"
    files = _git(wiki_root, "show", "--name-only", "--format=", "HEAD").split()
    assert files == [".gitignore"]
    (wiki_root / ".gitignore").write_text("mio\n", encoding="utf-8")
    ensure_wiki(wiki_root)
    assert (wiki_root / ".gitignore").read_text(encoding="utf-8") == "mio\n"
    assert _git(wiki_root, "log", "-1", "--format=%s").strip() == "Wiki: .gitignore"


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
    assert sorted(git.pending_paths()) == ["diario.md", "log.md"]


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
    assert not (wiki_root / ".git").exists()
    assert not git.available()
    with pytest.raises(WikiGitError):
        git.pending_paths()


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


def test_commit_ignores_unrelated_staged_files(wiki_root: Path) -> None:
    git = ensure_wiki(wiki_root)
    (wiki_root / "b.md").write_text("b", encoding="utf-8")
    (wiki_root / "c.md").write_text("c", encoding="utf-8")
    _git(wiki_root, "add", "b.md")
    assert git.commit(["c.md"], "only c")
    assert _git(wiki_root, "show", "--name-only", "--format=", "HEAD").split() == [
        "c.md"
    ]
    assert git.pending_paths() == ["b.md"]


def test_manual_rename_is_fully_committed(wiki_root: Path) -> None:
    git = ensure_wiki(wiki_root)
    _git(wiki_root, "mv", "log.md", "diario.md")
    assert git.commit(git.pending_paths(), "rename")
    assert git.pending_paths() == []
    assert not (wiki_root / "log.md").exists()
    assert "log.md" not in _git(wiki_root, "ls-files").split()


def test_commit_skips_unknown_paths(wiki_root: Path) -> None:
    git = ensure_wiki(wiki_root)
    (wiki_root / "log.md").write_text("# Diario\nx\n", encoding="utf-8")
    assert git.commit(["mai-esistito.md", "log.md"], "m")
    assert git.commit(["mai-esistito.md"], "m") is None


def test_user_git_config_does_not_interfere(
    wiki_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    hook = hooks / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    cfg = tmp_path / "gitconfig"
    cfg.write_text(
        f"[core]\n\thooksPath = {hooks}\n[commit]\n\tgpgsign = true\n"
        "[gpg]\n\tprogram = /bin/false\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Intruso")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "x@x")
    git = ensure_wiki(wiki_root)
    (wiki_root / "log.md").write_text("# Diario\nx\n", encoding="utf-8")
    assert git.commit(["log.md"], "m")
    assert (
        _git(wiki_root, "log", "-1", "--format=%an <%ae>").strip()
        == "Filo <filo@localhost>"
    )


def test_never_falls_through_to_parent_repo(tmp_path: Path) -> None:
    parent = tmp_path / "home"
    parent.mkdir()
    _git(parent, "init")
    (parent / "x.md").write_text("x", encoding="utf-8")
    _git(parent, "add", "x.md")
    _git(parent, "commit", "-m", "base")
    before = _git(parent, "rev-parse", "HEAD")
    root = parent / "FiloWiki"
    root.mkdir()
    (root / "a.md").write_text("a", encoding="utf-8")
    git = WikiGit(root)
    with pytest.raises(WikiGitError):
        git.commit(["a.md"], "m")
    with pytest.raises(WikiGitError):
        git.pending_paths()
    assert _git(parent, "rev-parse", "HEAD") == before


def test_env_takes_pathspecs_literally_and_drops_git_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in (
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
        "GIT_DIR",
    ):
        monkeypatch.setenv(key, "x")
    monkeypatch.setenv("GIT_LITERAL_PATHSPECS", "0")
    env = wiki_git._env()
    assert env["GIT_LITERAL_PATHSPECS"] == "1"
    for key in (
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
        "GIT_DIR",
    ):
        assert key not in env
