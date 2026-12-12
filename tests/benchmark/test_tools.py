"""Tests for the benchmark's tool adapters."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from benchmark import tools
from benchmark.dataset import Case, Label
from benchmark.tools import (
    ToolFailure,
    ToolResult,
    parse_detect_secrets,
    parse_gitleaks,
    parse_preflight,
    run_all,
    run_detect_secrets,
    run_gitleaks,
    run_preflight,
)
from benchmark.workspace import materialise
from tests import tokens

RANDOM = tokens.pseudo_random(40, seed="entropy")


def preflight_report(*findings: tuple[str, str, str]) -> str:
    return json.dumps(
        {
            "findings": [
                {"path": path, "rule_id": rule, "severity": severity}
                for path, rule, severity in findings
            ]
        }
    )


@pytest.fixture
def staged_repo(tmp_path: Path) -> Path:
    """Three staged cases: a provider token, an entropy-only string, a clean file."""
    cases = [
        Case("token", Label.SECRET, "c", "a.py", "n", f'KEY = "{tokens.github_token()}"\n'),
        Case("random", Label.SECRET, "c", "b.py", "n", f'_K = "{RANDOM}"\n'),
        Case("clean", Label.BENIGN, "c", "c.py", "n", "x = 1\nbreakpoint()\n"),
    ]
    materialise(cases, tmp_path / "repo")
    return tmp_path / "repo"


class TestParsePreflight:
    REPORT = preflight_report(
        ("c001/a.py", "PF001", "error"),
        ("c001/a.py", "PF002", "error"),
        ("c002/b.py", "PF003", "warning"),
        ("c003/c.py", "PF004", "error"),
        ("c004/d.py", "PF010", "warning"),
    )

    def test_only_secret_rules_count(self) -> None:
        assert parse_preflight(self.REPORT, blocking_only=False) == ["c001/a.py", "c002/b.py"]

    def test_blocking_only_drops_warnings(self) -> None:
        assert parse_preflight(self.REPORT, blocking_only=True) == ["c001/a.py"]

    def test_a_downgraded_secret_rule_is_not_blocking(self) -> None:
        report = preflight_report(("c001/a.py", "PF001", "warning"))
        assert parse_preflight(report, blocking_only=True) == []

    def test_invalid_json_is_a_tool_failure(self) -> None:
        with pytest.raises(ToolFailure, match="preflight did not print valid JSON"):
            parse_preflight("Traceback ...", blocking_only=True)


class TestParseDetectSecrets:
    def test_files_with_findings(self) -> None:
        report = json.dumps(
            {
                "version": "1.5.0",
                "results": {
                    "c002\\b.py": [{"type": "Secret Keyword", "line_number": 1}],
                    "c001/a.py": [{"type": "AWS Access Key", "line_number": 2}],
                    "c003/c.py": [],
                },
            }
        )
        assert parse_detect_secrets(report) == ["c001/a.py", "c002\\b.py"]

    def test_clean_scan(self) -> None:
        assert parse_detect_secrets(json.dumps({"results": {}})) == []

    def test_invalid_json_is_a_tool_failure(self) -> None:
        with pytest.raises(ToolFailure, match="detect-secrets did not print valid JSON"):
            parse_detect_secrets("")


class TestParseGitleaks:
    def test_files_with_findings(self) -> None:
        report = json.dumps(
            [
                {"RuleID": "github-pat", "File": "c001/a.py", "StartLine": 1},
                {"RuleID": "generic-api-key", "File": "c001/a.py", "StartLine": 2},
                {"RuleID": "aws-access-token", "File": "c007/deploy.env", "StartLine": 2},
            ]
        )
        assert parse_gitleaks(report) == ["c001/a.py", "c007/deploy.env"]

    def test_no_findings(self) -> None:
        assert parse_gitleaks("[]") == []
        assert parse_gitleaks("") == []

    def test_unexpected_shape_is_a_tool_failure(self) -> None:
        with pytest.raises(ToolFailure, match="not a list"):
            parse_gitleaks('{"error": "x"}')


class TestRunPreflight:
    def test_blocking_findings(self, staged_repo: Path) -> None:
        result = run_preflight(staged_repo, blocking_only=True)
        assert result.name == "git-preflight (blocking findings)"
        assert result.ran
        assert result.version
        assert result.flagged_paths == ("c001/a.py",)

    def test_all_findings_include_warnings(self, staged_repo: Path) -> None:
        result = run_preflight(staged_repo, blocking_only=False)
        assert result.name == "git-preflight (all findings)"
        assert result.flagged_paths == ("c001/a.py", "c002/b.py")

    def test_failure_to_run_is_a_tool_failure(self, tmp_path: Path) -> None:
        with pytest.raises(ToolFailure, match="preflight exited with 2"):
            run_preflight(tmp_path, blocking_only=True)


class TestRunDetectSecrets:
    def test_skipped_when_not_installed(
        self, staged_repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
        result = run_detect_secrets(staged_repo)
        assert not result.ran
        assert result.skipped == "not installed (pip install detect-secrets)"

    def test_runs_when_installed(self, staged_repo: Path) -> None:
        pytest.importorskip("detect_secrets")
        result = run_detect_secrets(staged_repo)
        assert result.ran
        assert result.version
        assert result.command == "detect-secrets scan --no-verify"
        assert result.flagged_paths is not None
        assert all(path.startswith("c0") for path in result.flagged_paths)


class TestRunGitleaks:
    def test_skipped_when_not_installed(
        self, staged_repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(shutil, "which", lambda name: None)
        result = run_gitleaks(staged_repo)
        assert not result.ran
        assert result.skipped is not None
        assert result.skipped.startswith("not installed")

    def fake_gitleaks(
        self, monkeypatch: pytest.MonkeyPatch, *, accepts: str, findings: str = "[]"
    ) -> list[list[str]]:
        """Replace the subprocess call with a stand-in for one gitleaks generation."""
        calls: list[list[str]] = []

        def run(
            command: list[str], cwd: Path, timeout: float = 0
        ) -> subprocess.CompletedProcess[str]:
            calls.append(command)
            if command[1] == "version":
                return subprocess.CompletedProcess(command, 0, "v8.21.2\n", "")
            if command[1] != accepts:
                return subprocess.CompletedProcess(command, 1, "", f"unknown command {command[1]}")
            Path(command[command.index("--report-path") + 1]).write_text(findings, "utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")

        monkeypatch.setattr(shutil, "which", lambda name: "gitleaks")
        monkeypatch.setattr(tools, "_run", run)
        return calls

    def test_older_releases_use_protect(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        findings = json.dumps([{"File": "c001/a.py", "StartLine": 1, "EndLine": 1}])
        calls = self.fake_gitleaks(monkeypatch, accepts="protect", findings=findings)
        result = run_gitleaks(tmp_path)
        assert result.flagged_paths == ("c001/a.py",)
        assert result.version == "8.21.2"
        assert result.command == "gitleaks protect --staged"
        assert calls[0][1:3] == ["protect", "--staged"]

    def test_newer_releases_use_the_git_command(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.fake_gitleaks(monkeypatch, accepts="git")
        result = run_gitleaks(tmp_path)
        assert result.flagged_paths == ()
        assert result.command == "gitleaks git --pre-commit --staged"

    def test_neither_command_working_is_a_tool_failure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.fake_gitleaks(monkeypatch, accepts="nothing")
        with pytest.raises(ToolFailure, match="could not scan the staged changes"):
            run_gitleaks(tmp_path)


class TestRunAll:
    def test_a_failing_tool_is_reported_as_skipped(self, tmp_path: Path) -> None:
        def broken(repo: Path) -> ToolResult:
            raise ToolFailure("boom")

        def working(repo: Path) -> ToolResult:
            return ToolResult("working", flagged_paths=())

        results = run_all(tmp_path, [("broken", broken), ("working", working)])
        assert [(result.name, result.ran) for result in results] == [
            ("broken", False),
            ("working", True),
        ]
        assert results[0].skipped == "failed: boom"

    def test_default_runners_cover_every_tool(self) -> None:
        assert [name for name, _ in tools.RUNNERS] == [
            "git-preflight (blocking findings)",
            "git-preflight (all findings)",
            "gitleaks",
            "detect-secrets",
        ]

    def test_missing_executable_is_a_tool_failure(self, tmp_path: Path) -> None:
        with pytest.raises(ToolFailure, match="could not run"):
            tools._run(["definitely-not-a-real-program-xyz"], tmp_path)

    def test_a_tool_that_exceeds_its_time_limit_is_a_tool_failure(self, tmp_path: Path) -> None:
        sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
        with pytest.raises(ToolFailure, match="timed out"):
            tools._run(sleeper, tmp_path, timeout=0.5)


def test_detect_secrets_is_run_offline(staged_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verification would send the dataset's values to provider APIs."""
    pytest.importorskip("detect_secrets")
    commands: list[list[str]] = []
    real_run = tools._run

    def spy(
        command: list[str], cwd: Path, timeout: float = tools.TIMEOUT_SECONDS
    ) -> subprocess.CompletedProcess[str]:
        commands.append(list(command))
        return real_run(command, cwd, timeout)

    monkeypatch.setattr(tools, "_run", spy)
    run_detect_secrets(staged_repo)
    assert commands[0][-2:] == ["scan", "--no-verify"]
