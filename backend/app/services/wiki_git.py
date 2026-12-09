"""Thin wrapper over the ``git`` CLI for the wiki repository.

Every call runs inside the wiki root with a fixed identity, so it never
depends on the user's git configuration.
"""

import shutil
import subprocess
from pathlib import Path

_IDENTITY = ["-c", "user.name=Filo", "-c", "user.email=filo@localhost"]
_TIMEOUT_S = 30


class WikiGitError(Exception):
    """A git command failed or git is unavailable."""


class WikiGit:
    def __init__(self, root: Path) -> None:
        self.root = root

    def available(self) -> bool:
        return shutil.which("git") is not None and (self.root / ".git").exists()

    def _run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        try:
            result = subprocess.run(
                ["git", *_IDENTITY, *args],
                cwd=self.root,
                check=False,
                capture_output=True,
                text=True,
                timeout=_TIMEOUT_S,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise WikiGitError(f"git {args[0]}: {exc}") from exc
        if check and result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise WikiGitError(f"git {args[0]} failed: {detail}")
        return result

    def init(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self._run("init")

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
            if "R" in status or "C" in status:
                i += 1  # the following entry is the rename/copy source
        return paths

    def commit(self, paths: list[str], message: str) -> str | None:
        if not paths:
            return None
        self._run("add", "-A", "--", *paths)
        staged = self._run("diff", "--cached", "--quiet", check=False)
        if staged.returncode == 0:
            return None
        self._run("commit", "-m", message)
        return self._run("rev-parse", "HEAD").stdout.strip()

    def revert(self, sha: str) -> str:
        result = self._run("revert", "--no-edit", sha, check=False)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            self._run("revert", "--abort", check=False)
            raise WikiGitError(f"conflitto: {detail}")
        return self._run("rev-parse", "HEAD").stdout.strip()
