"""Thin wrapper over the ``git`` CLI for the wiki repository.

Every call runs inside the wiki root with a fixed identity, so it never
depends on the user's git configuration.
"""

import os
import shutil
import subprocess
from pathlib import Path

_CONFIG = [
    "-c",
    "user.name=Filo",
    "-c",
    "user.email=filo@localhost",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "commit.gpgsign=false",
]
_TIMEOUT_S = 30
_STRIPPED_ENV_PREFIXES = ("GIT_AUTHOR_", "GIT_COMMITTER_")
_STRIPPED_ENV = {
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
}


class WikiGitError(Exception):
    """A git command failed or git is unavailable."""


def _env() -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in _STRIPPED_ENV and not k.startswith(_STRIPPED_ENV_PREFIXES)
    }
    # Paths are file names (a user may name a file ":x.md" or "*.md"), never
    # pathspec magic or globs.
    env["GIT_LITERAL_PATHSPECS"] = "1"
    return env


class WikiGit:
    def __init__(self, root: Path) -> None:
        self.root = root

    def available(self) -> bool:
        return shutil.which("git") is not None and (self.root / ".git").exists()

    def _run(
        self, *args: str, check: bool = True, init: bool = False
    ) -> subprocess.CompletedProcess[str]:
        if shutil.which("git") is None:
            raise WikiGitError("git non disponibile")
        git_dir = self.root / ".git"
        scope: list[str] = []
        if not init:
            # Never fall through to a parent repository (e.g. a HOME that is a repo).
            if not git_dir.exists():
                raise WikiGitError(f"nessun repository git in {self.root}")
            scope = [f"--git-dir={git_dir}", f"--work-tree={self.root}"]
        try:
            result = subprocess.run(
                ["git", *scope, *_CONFIG, *args],
                cwd=self.root,
                check=False,
                capture_output=True,
                text=True,
                timeout=_TIMEOUT_S,
                stdin=subprocess.DEVNULL,
                env=_env(),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise WikiGitError(f"git {args[0]}: {exc}") from exc
        if check and result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise WikiGitError(f"git {args[0]} failed: {detail}")
        return result

    def init(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self._run("init", init=True)

    def pending_paths(self) -> list[str]:
        out = self._run("status", "--porcelain", "-uall", "-z").stdout
        entries = out.split("\0")
        paths: list[str] = []
        i = 0
        while i < len(entries):
            entry = entries[i]
            i += 1
            if len(entry) < 4:
                continue
            status, path = entry[:2], entry[3:]
            paths.append(path)
            if ("R" in status or "C" in status) and i < len(entries) and entries[i]:
                paths.append(entries[i])  # rename/copy source: it was removed or kept
                i += 1
        return paths

    def commit(self, paths: list[str], message: str) -> str | None:
        if not paths:
            return None
        in_index = set(self._run("ls-files", "-z", "--", *paths).stdout.split("\0"))
        head = self._run(
            "ls-tree", "-r", "--name-only", "-z", "HEAD", "--", *paths, check=False
        )
        in_head = set(head.stdout.split("\0")) if head.returncode == 0 else set()
        # Paths that neither exist nor are tracked would make git fail on the pathspec.
        known = [
            p
            for p in paths
            if (self.root / p).exists() or p in in_index or p in in_head
        ]
        if not known:
            return None
        addable = [p for p in known if (self.root / p).exists() or p in in_index]
        if addable:
            self._run("add", "-A", "--", *addable)
        # Only-semantics: unrelated paths already staged stay out of this commit.
        if (
            self._run(
                "diff", "--cached", "--quiet", "--", *known, check=False
            ).returncode
            == 0
        ):
            return None
        self._run("commit", "-m", message, "--", *known)
        return self._run("rev-parse", "HEAD").stdout.strip()

    def revert(self, sha: str) -> str:
        result = self._run("revert", "--no-edit", sha, check=False)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            self._run("revert", "--abort", check=False)
            raise WikiGitError(f"conflitto: {detail}")
        return self._run("rev-parse", "HEAD").stdout.strip()
