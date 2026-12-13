"""Tests for the ``preflight pr-summary`` command."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from preflight.cli import EXIT_ERROR, EXIT_OK, app
from tests.conftest import GitRepo
from tests.helpers import plain_text

runner = CliRunner()

HEADINGS = [
    "## Summary of Changes",
    "## Files Modified by Category",
    "## Risk/Impact Checklist",
    "## Test Plan",
]


def headings(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("## ")]


@pytest.fixture
def feature(in_repo: GitRepo) -> GitRepo:
    """A repository on branch ``feature`` with two commits that ``main`` lacks."""
    in_repo.write("README.md", "# Project\n")
    in_repo.commit("docs: add readme")
    in_repo.git("switch", "-q", "-c", "feature")
    in_repo.write("src/billing.py", "def total(items):\n    return sum(items)\n")
    in_repo.commit("feat: add billing totals")
    in_repo.write("tests/test_billing.py", "def test_total():\n    assert True\n")
    in_repo.commit("test: cover billing totals")
    return in_repo


class TestBranchMode:
    def test_detects_the_base_and_prints_markdown(self, feature: GitRepo) -> None:
        result = runner.invoke(app, ["pr-summary"])
        assert result.exit_code == EXIT_OK
        assert headings(result.stdout) == HEADINGS
        assert "- Compared: changes since main." in result.stdout
        assert "- 2 files changed (2 added), +4 -0 lines." in result.stdout

    def test_lists_the_commits_oldest_first(self, feature: GitRepo) -> None:
        result = runner.invoke(app, ["pr-summary"])
        expected = "Commits (2):\n\n- feat: add billing totals\n- test: cover billing totals\n"
        assert expected in result.stdout

    def test_leaves_out_changes_that_are_already_on_the_base(self, feature: GitRepo) -> None:
        assert "README.md" not in runner.invoke(app, ["pr-summary"]).stdout

    def test_explicit_base(self, feature: GitRepo) -> None:
        result = runner.invoke(app, ["pr-summary", "--branch", "HEAD~1"])
        assert result.exit_code == EXIT_OK
        assert "- Compared: changes since HEAD~1." in result.stdout
        assert "Commits (1):\n\n- test: cover billing totals\n" in result.stdout
        assert "src/billing.py" not in result.stdout

    def test_uncommitted_work_is_not_part_of_the_branch(self, feature: GitRepo) -> None:
        feature.write("src/draft.py", "x = 1\n")
        feature.stage()
        assert "src/draft.py" not in runner.invoke(app, ["pr-summary"]).stdout

    def test_branch_without_changes_says_so(self, in_repo: GitRepo) -> None:
        in_repo.write("README.md", "# Project\n")
        in_repo.commit("docs: add readme")
        result = runner.invoke(app, ["pr-summary"])
        assert result.exit_code == EXIT_OK
        assert "No changes found in the changes since main." in result.stdout

    def test_findings_do_not_change_the_exit_code(self, feature: GitRepo) -> None:
        feature.write("src/billing.py", "def total(items):\n    breakpoint()\n")
        feature.commit("wip: debug")
        result = runner.invoke(app, ["pr-summary"])
        assert result.exit_code == EXIT_OK
        assert "- [ ] Fix 1 blocking preflight finding: PF004 in `src/billing.py:2`." in (
            result.stdout
        )


class TestStagedMode:
    def test_describes_the_index(self, feature: GitRepo) -> None:
        feature.write("docs/guide.md", "# Guide\n")
        feature.stage()
        result = runner.invoke(app, ["pr-summary", "--staged"])
        assert result.exit_code == EXIT_OK
        assert "- Compared: staged changes." in result.stdout
        assert "- `docs/guide.md` (added, +1 -0)" in result.stdout
        assert "Commits" not in result.stdout
        assert "src/billing.py" not in result.stdout

    def test_works_before_the_first_commit(self, in_repo: GitRepo) -> None:
        in_repo.write("README.md", "# Project\n")
        in_repo.stage()
        result = runner.invoke(app, ["pr-summary", "--staged"])
        assert result.exit_code == EXIT_OK
        assert "- `README.md` (added, +1 -0)" in result.stdout


class TestOutFile:
    def test_writes_the_file_and_keeps_stdout_empty(self, feature: GitRepo, tmp_path: Path) -> None:
        target = tmp_path / "PR_BODY.md"
        result = runner.invoke(app, ["pr-summary", "--out", str(target)])
        assert result.exit_code == EXIT_OK
        assert result.stdout == ""
        assert result.stderr == f"preflight: wrote {target}\n"
        assert headings(target.read_text(encoding="utf-8")) == HEADINGS

    def test_file_has_lf_endings_and_matches_stdout(self, feature: GitRepo, tmp_path: Path) -> None:
        target = tmp_path / "PR_BODY.md"
        runner.invoke(app, ["pr-summary", "--out", str(target)])
        data = target.read_bytes()
        assert b"\r" not in data
        assert data.decode("utf-8") == runner.invoke(app, ["pr-summary"]).stdout

    def test_unwritable_path_is_an_error(self, feature: GitRepo, tmp_path: Path) -> None:
        result = runner.invoke(app, ["pr-summary", "--out", str(tmp_path / "missing" / "x.md")])
        assert result.exit_code == EXIT_ERROR
        assert "preflight: error: cannot write" in result.stderr


class TestErrors:
    def test_no_base_to_detect(self, in_repo: GitRepo) -> None:
        in_repo.git("switch", "-q", "-c", "work")
        in_repo.write("README.md", "# Project\n")
        in_repo.commit("docs: add readme")
        in_repo.git("branch", "-D", "main", check=False)
        result = runner.invoke(app, ["pr-summary"])
        assert result.exit_code == EXIT_ERROR
        assert "cannot detect a base branch; pass --branch BASE" in result.stderr
        assert result.stdout == ""

    def test_unknown_base(self, feature: GitRepo) -> None:
        result = runner.invoke(app, ["pr-summary", "--branch", "no-such-branch"])
        assert result.exit_code == EXIT_ERROR
        assert "preflight: error:" in result.stderr

    def test_staged_and_branch_cannot_be_combined(self, feature: GitRepo) -> None:
        result = runner.invoke(app, ["pr-summary", "--staged", "--branch", "main"])
        assert result.exit_code == EXIT_ERROR
        assert "--staged and --branch cannot be combined" in result.stderr

    def test_outside_a_repository(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_git_env: None
    ) -> None:
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
        result = runner.invoke(app, ["pr-summary"])
        assert result.exit_code == EXIT_ERROR
        assert "preflight: error:" in result.stderr

    def test_invalid_config(self, feature: GitRepo) -> None:
        feature.write(".preflight.toml", "max_file_size_kb = 0\n")
        result = runner.invoke(app, ["pr-summary"])
        assert result.exit_code == EXIT_ERROR
        assert "preflight: error:" in result.stderr


def test_help_lists_pr_summary() -> None:
    result = runner.invoke(app, ["--help"])
    assert "pr-summary" in plain_text(result.stdout)
