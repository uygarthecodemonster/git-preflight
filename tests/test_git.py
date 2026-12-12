"""Tests for the git command wrapper."""

from __future__ import annotations

from pathlib import Path

import pytest

from preflight.git import GitError, repo_root, run_git
from tests.conftest import GitRepo


class TestRunGit:
    def test_returns_stdout(self, repo: GitRepo) -> None:
        assert run_git(["rev-parse", "--is-inside-work-tree"], repo.root).strip() == "true"

    def test_failure_raises_with_the_message_from_git(self, repo: GitRepo) -> None:
        with pytest.raises(GitError, match="Needed a single revision"):
            run_git(["rev-parse", "--verify", "unknown-ref"], repo.root)

    def test_failure_without_stderr_names_the_command(self, repo: GitRepo) -> None:
        with pytest.raises(GitError, match="git rev-parse exited with status 1"):
            run_git(["rev-parse", "--verify", "--quiet", "unknown-ref"], repo.root)

    def test_stdin_is_passed_through(self, repo: GitRepo) -> None:
        digest = run_git(["hash-object", "--stdin"], repo.root, stdin="hello\n").strip()
        assert digest == "ce013625030ba8dba906f756967f9e9ca394464a"

    def test_output_keeps_carriage_returns(self, repo: GitRepo) -> None:
        repo.write("win.txt", b"one\r\ntwo\r\n")
        repo.stage()
        assert "+one\r\n" in run_git(["diff", "--cached"], repo.root)

    def test_non_utf8_output_does_not_fail(self, repo: GitRepo) -> None:
        repo.write("latin.txt", b"caf\xe9\n")
        repo.stage()
        assert "+caf\ufffd\n" in run_git(["diff", "--cached"], repo.root)

    def test_missing_git_executable(self, repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PATH", "")
        with pytest.raises(GitError, match="git executable not found"):
            run_git(["status"], repo.root)

    def test_missing_working_directory(self, tmp_path: Path) -> None:
        with pytest.raises(GitError, match="git"):
            run_git(["status"], tmp_path / "does-not-exist")


class TestRepoRoot:
    def test_from_the_top_level(self, repo: GitRepo) -> None:
        assert repo_root(repo.root).resolve() == repo.root.resolve()

    def test_from_a_subdirectory(self, repo: GitRepo) -> None:
        nested = repo.root / "src" / "pkg"
        nested.mkdir(parents=True)
        assert repo_root(nested).resolve() == repo.root.resolve()

    def test_outside_a_repository(self, tmp_path: Path, isolated_git_env: None) -> None:
        with pytest.raises(GitError, match="not inside a git repository"):
            repo_root(tmp_path)
