"""Tests for the check runner."""

from __future__ import annotations

from pathlib import Path

import pytest

from preflight.config import ConfigError
from preflight.findings import Finding, Severity
from preflight.git import DiffMode, DiffSource, GitError
from preflight.runner import CheckResult, run_check
from tests import tokens
from tests.conftest import GitRepo


def _finding(severity: Severity) -> Finding:
    return Finding(rule_id="PF001", severity=severity, path="a.py", line=1, message="m")


def _result(*severities: Severity) -> CheckResult:
    return CheckResult(DiffSource(), (), tuple(_finding(severity) for severity in severities))


class TestCheckResult:
    def test_counts_by_severity(self) -> None:
        result = _result(Severity.ERROR, Severity.WARNING, Severity.WARNING)
        assert result.count(Severity.ERROR) == 1
        assert result.count(Severity.WARNING) == 2
        assert result.count(Severity.INFO) == 0

    def test_clean_result_does_not_block(self) -> None:
        assert not _result().is_blocking()
        assert not _result().is_blocking(strict=True)

    def test_errors_block(self) -> None:
        assert _result(Severity.ERROR).is_blocking()

    def test_warnings_block_only_in_strict_mode(self) -> None:
        result = _result(Severity.WARNING)
        assert not result.is_blocking()
        assert result.is_blocking(strict=True)

    def test_infos_never_block(self) -> None:
        assert not _result(Severity.INFO).is_blocking(strict=True)

    def test_only_errors_drops_everything_else(self) -> None:
        result = _result(Severity.ERROR, Severity.WARNING, Severity.INFO).only_errors()
        assert [finding.severity for finding in result.findings] == [Severity.ERROR]


class TestRunCheck:
    def test_clean_repository(self, repo: GitRepo) -> None:
        result = run_check(repo.root, DiffSource())
        assert result.files == ()
        assert result.findings == ()

    def test_findings_from_staged_changes(self, repo: GitRepo) -> None:
        repo.write("settings.py", f'KEY = "{tokens.aws_access_key_id()}"\n')
        repo.write("notes.md", "# TODO: write\n")
        repo.stage()
        result = run_check(repo.root, DiffSource())
        assert [file.path for file in result.files] == ["notes.md", "settings.py"]
        assert [(f.path, f.line, f.rule_id) for f in result.findings] == [
            ("notes.md", 1, "PF006"),
            ("settings.py", None, "PF010"),
            ("settings.py", 1, "PF001"),
        ]

    def test_include_tests_checks_fixtures_for_named_secrets(self, repo: GitRepo) -> None:
        repo.write("tests/fixtures/settings.py", f'password = "{tokens.pseudo_random(20)}"\n')
        repo.stage()
        assert run_check(repo.root, DiffSource()).findings == ()
        findings = run_check(repo.root, DiffSource(), include_tests=True).findings
        assert [(f.path, f.line, f.rule_id) for f in findings] == [
            ("tests/fixtures/settings.py", 1, "PF002")
        ]

    def test_runs_from_a_subdirectory(self, repo: GitRepo) -> None:
        repo.write("pkg/notes.md", "# TODO: write\n")
        repo.stage()
        result = run_check(repo.root / "pkg", DiffSource())
        assert [finding.path for finding in result.findings] == ["pkg/notes.md"]

    def test_source_selects_the_changes(self, repo: GitRepo) -> None:
        repo.write("notes.md", "plain\n")
        repo.commit()
        repo.write("notes.md", "plain\n<!-- FIXME -->\n")
        assert run_check(repo.root, DiffSource()).findings == ()
        (finding,) = run_check(repo.root, DiffSource(DiffMode.UNSTAGED)).findings
        assert (finding.rule_id, finding.line) == ("PF006", 2)

    def test_repository_config_is_applied(self, repo: GitRepo) -> None:
        repo.write(".preflight.toml", 'disable = ["PF006"]\n')
        repo.write("notes.md", "# TODO: write\n")
        repo.stage()
        assert run_check(repo.root, DiffSource()).findings == ()

    def test_explicit_config_is_applied(self, repo: GitRepo, tmp_path: Path) -> None:
        config = tmp_path / "strict.toml"
        config.write_text('[severity]\nPF006 = "error"\n', encoding="utf-8")
        repo.write("notes.md", "# TODO: write\n")
        repo.stage()
        result = run_check(repo.root, DiffSource(), config_path=config)
        assert result.is_blocking()

    def test_large_staged_binary_uses_its_real_size(self, repo: GitRepo) -> None:
        repo.write(".preflight.toml", "max_file_size_kb = 1\n")
        repo.write("assets/photo.png", bytes(range(256)) * 8)
        repo.stage()
        (finding,) = run_check(repo.root, DiffSource()).findings
        assert finding.rule_id == "PF007"
        assert finding.message == "File is 2 KB, over the 1 KB limit"

    def test_invalid_config_is_reported(self, repo: GitRepo) -> None:
        repo.write(".preflight.toml", "ignroe = []\n")
        with pytest.raises(ConfigError, match="unknown setting"):
            run_check(repo.root, DiffSource())

    def test_outside_a_repository(self, tmp_path: Path, isolated_git_env: None) -> None:
        with pytest.raises(GitError, match="not inside a git repository"):
            run_check(tmp_path, DiffSource())
