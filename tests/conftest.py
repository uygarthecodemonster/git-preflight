"""Shared fixtures: throwaway git repositories isolated from the user's config."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


class GitRepo:
    """A temporary repository driven through the real ``git`` binary."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def git(self, *args: str, check: bool = True) -> str:
        """Run git in the repository and return its stdout, undecoded endings intact."""
        result = subprocess.run(
            ["git", *args],
            cwd=self.root,
            capture_output=True,
            check=False,
        )
        stdout = result.stdout.decode("utf-8", errors="replace")
        if check and result.returncode != 0:
            stderr = result.stderr.decode("utf-8", errors="replace")
            raise AssertionError(f"git {' '.join(args)} failed: {stderr or stdout}")
        return stdout

    def write(self, relative: str, content: str | bytes) -> Path:
        """Write a file byte-for-byte, creating parent directories."""
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        data = content.encode("utf-8") if isinstance(content, str) else content
        path.write_bytes(data)
        return path

    def stage(self, *paths: str) -> None:
        self.git("add", "--", *paths) if paths else self.git("add", "-A")

    def commit(self, message: str = "commit") -> None:
        """Stage everything and commit it."""
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)


# Variables that make rich style output that is not going to a terminal, or
# strip styling a test expects. Typer reads its own copies once, at import,
# so its help text can still be coloured; tests.helpers.plain_text covers that.
COLOUR_VARIABLES = ("FORCE_COLOR", "TTY_COMPATIBLE", "NO_COLOR")


@pytest.fixture(autouse=True)
def plain_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the machine's colour settings out of every test.

    Tests compare the reports preflight and the benchmark print. A developer
    or CI job with ``FORCE_COLOR`` set would otherwise get those reports
    with escape codes and see the tests fail. Child processes inherit the
    environment, so this covers subprocess tests too.
    """
    for name in COLOUR_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def isolated_git_env(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Make git ignore the machine's configuration for the current test.

    Child processes inherit the environment, so this also covers git commands
    started by the code under test.
    """
    empty_config = tmp_path_factory.mktemp("gitconfig") / "config"
    empty_config.write_text(
        "[core]\n\tautocrlf = false\n[commit]\n\tgpgsign = false\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty_config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test Author")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "author@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test Author")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "author@example.com")
    for variable in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture
def repo(tmp_path: Path, isolated_git_env: None) -> GitRepo:
    """An empty repository on branch ``main`` with no commits."""
    root = tmp_path / "repo"
    root.mkdir()
    git_repo = GitRepo(root)
    git_repo.git("init", "-q", "-b", "main")
    return git_repo


@pytest.fixture
def in_repo(repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> GitRepo:
    """The ``repo`` fixture, with the process working directory inside it."""
    monkeypatch.chdir(repo.root)
    return repo
