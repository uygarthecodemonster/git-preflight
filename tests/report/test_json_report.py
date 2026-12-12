"""Tests for the JSON report."""

from __future__ import annotations

import json

from preflight import __version__
from preflight.findings import Finding, Severity
from preflight.git import DiffMode, DiffSource
from preflight.report.json_report import render_json
from preflight.runner import CheckResult
from tests.helpers import added_file

FILES = (added_file("src/app.py", ["x"]), added_file("src/settings.py", ["x"]))
SECRET = Finding(
    rule_id="PF001",
    severity=Severity.ERROR,
    path="src/settings.py",
    line=12,
    message="AWS access key ID detected",
    snippet='AWS_KEY = "AKIA****"',
    fix="Remove the secret.",
)
NO_TEST = Finding(
    rule_id="PF010",
    severity=Severity.WARNING,
    path="src/app.py",
    line=None,
    message="New source file has no matching test change",
)


def test_full_document() -> None:
    result = CheckResult(DiffSource(DiffMode.BRANCH, "origin/main"), FILES, (NO_TEST, SECRET))
    assert json.loads(render_json(result)) == {
        "schema_version": 1,
        "tool": {"name": "git-preflight", "version": __version__},
        "source": {"mode": "branch", "base": "origin/main"},
        "summary": {
            "files_checked": 2,
            "findings": 2,
            "errors": 1,
            "warnings": 1,
            "infos": 0,
            "blocking": True,
        },
        "findings": [
            {
                "rule_id": "PF010",
                "rule_name": "missing-test",
                "severity": "warning",
                "path": "src/app.py",
                "line": None,
                "message": "New source file has no matching test change",
                "snippet": None,
                "fix": "",
            },
            {
                "rule_id": "PF001",
                "rule_name": "secret-token",
                "severity": "error",
                "path": "src/settings.py",
                "line": 12,
                "message": "AWS access key ID detected",
                "snippet": 'AWS_KEY = "AKIA****"',
                "fix": "Remove the secret.",
            },
        ],
    }


def test_clean_result() -> None:
    document = json.loads(render_json(CheckResult(DiffSource(), (), ())))
    assert document["source"] == {"mode": "staged", "base": None}
    assert document["summary"]["blocking"] is False
    assert document["findings"] == []


def test_blocking_reflects_strict_mode() -> None:
    result = CheckResult(DiffSource(), FILES, (NO_TEST,))
    assert json.loads(render_json(result))["summary"]["blocking"] is False
    assert json.loads(render_json(result, strict=True))["summary"]["blocking"] is True


def test_output_is_ascii_and_round_trips_unicode() -> None:
    finding = Finding(
        rule_id="PF006",
        severity=Severity.WARNING,
        path="docs/café.md",
        line=1,
        message="New TODO comment",
        snippet="<!-- TODO: übersetzen 日本語 -->",
    )
    text = render_json(CheckResult(DiffSource(), FILES, (finding,)))
    assert text.isascii()
    restored = json.loads(text)["findings"][0]
    assert restored["path"] == "docs/café.md"
    assert restored["snippet"] == "<!-- TODO: übersetzen 日本語 -->"


def test_output_is_deterministic() -> None:
    result = CheckResult(DiffSource(), FILES, (NO_TEST, SECRET))
    assert render_json(result) == render_json(result)
