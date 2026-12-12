"""Tests for findings and severities."""

from __future__ import annotations

import pytest

from preflight.findings import Finding, Severity


def _finding(path: str = "a.py", line: int | None = 1, rule_id: str = "PF001") -> Finding:
    return Finding(
        rule_id=rule_id, severity=Severity.ERROR, path=path, line=line, message="problem"
    )


def test_severities_rank_from_most_to_least_severe() -> None:
    assert sorted(Severity, key=lambda severity: severity.rank) == [
        Severity.ERROR,
        Severity.WARNING,
        Severity.INFO,
    ]


def test_severity_parses_from_its_config_spelling() -> None:
    assert Severity("warning") is Severity.WARNING
    with pytest.raises(ValueError, match="fatal"):
        Severity("fatal")


@pytest.mark.parametrize(
    ("severity", "blocking"),
    [(Severity.ERROR, True), (Severity.WARNING, False), (Severity.INFO, False)],
)
def test_only_errors_block(severity: Severity, blocking: bool) -> None:
    finding = Finding(rule_id="PF001", severity=severity, path="a.py", line=1, message="m")
    assert finding.is_blocking is blocking


def test_findings_sort_by_path_then_line_then_rule() -> None:
    findings = [
        _finding("b.py", 1),
        _finding("a.py", 9, "PF002"),
        _finding("a.py", 9, "PF001"),
        _finding("a.py", 2),
        _finding("a.py", None),
    ]
    ordered = sorted(findings, key=lambda finding: finding.sort_key)
    assert [(f.path, f.line, f.rule_id) for f in ordered] == [
        ("a.py", None, "PF001"),
        ("a.py", 2, "PF001"),
        ("a.py", 9, "PF001"),
        ("a.py", 9, "PF002"),
        ("b.py", 1, "PF001"),
    ]


def test_snippet_and_fix_are_optional() -> None:
    finding = _finding()
    assert finding.snippet is None
    assert finding.fix == ""
