"""Tests for the terminal report."""

from __future__ import annotations

import io

from rich.console import Console

from preflight.findings import Finding, Severity
from preflight.git import DiffMode, DiffSource
from preflight.report.terminal import render_terminal
from preflight.runner import CheckResult
from tests.helpers import added_file

FILES = (
    added_file("src/app.py", ["x"]),
    added_file("src/settings.py", ["x"]),
    added_file("README.md", ["x"]),
)
SECRET = Finding(
    rule_id="PF001",
    severity=Severity.ERROR,
    path="src/settings.py",
    line=12,
    message="AWS access key ID detected",
    snippet='AWS_KEY = "AKIA****"',
    fix="Remove the secret.",
)
PRINT = Finding(
    rule_id="PF005",
    severity=Severity.WARNING,
    path="src/app.py",
    line=3,
    message="Debug output 'print'",
    snippet="print(rows[0])",
    fix="Remove the call.",
)
NO_TEST = Finding(
    rule_id="PF010",
    severity=Severity.WARNING,
    path="src/app.py",
    line=None,
    message="New source file has no matching test change",
    fix="Add a test.",
)
NOTE = Finding(rule_id="PF006", severity=Severity.INFO, path="README.md", line=1, message="Note")


def _render(result: CheckResult, *, width: int = 200) -> str:
    stream = io.StringIO()
    render_terminal(result, Console(file=stream, width=width, color_system=None))
    return stream.getvalue()


def _result(*findings: Finding, source: DiffSource | None = None) -> CheckResult:
    ordered = tuple(sorted(findings, key=lambda finding: finding.sort_key))
    return CheckResult(source or DiffSource(), FILES, ordered)


def test_findings_are_grouped_by_file_with_all_details() -> None:
    assert _render(_result(SECRET, PRINT, NO_TEST)) == (
        "src/app.py\n"
        "      -   WARN   PF010  New source file has no matching test change\n"
        "         fix: Add a test.\n"
        "      3   WARN   PF005  Debug output 'print'\n"
        "         | print(rows[0])\n"
        "         fix: Remove the call.\n"
        "\n"
        "src/settings.py\n"
        "     12   ERROR  PF001  AWS access key ID detected\n"
        '         | AWS_KEY = "AKIA****"\n'
        "         fix: Remove the secret.\n"
        "\n"
        "preflight: 3 problems (1 error, 2 warnings) in 2 of 3 changed files (staged changes).\n"
    )


def test_finding_without_snippet_or_fix_is_one_line() -> None:
    assert _render(_result(NOTE)) == (
        "README.md\n"
        "      1   INFO   PF006  Note\n"
        "\n"
        "preflight: 1 problem (1 info) in 1 of 3 changed files (staged changes).\n"
    )


def test_clean_result() -> None:
    assert _render(_result()) == "preflight: no problems in 3 changed files (staged changes).\n"


def test_single_file_is_not_pluralised() -> None:
    result = CheckResult(DiffSource(), FILES[:1], ())
    assert _render(result) == "preflight: no problems in 1 changed file (staged changes).\n"


def test_nothing_to_check() -> None:
    result = CheckResult(DiffSource(DiffMode.UNSTAGED), (), ())
    assert _render(result) == "preflight: nothing to check, no unstaged changes.\n"


def test_summary_names_the_comparison() -> None:
    source = DiffSource(DiffMode.BRANCH, "origin/main")
    assert _render(_result(source=source)).endswith("(changes since origin/main).\n")


def test_snippet_with_markup_characters_is_printed_literally() -> None:
    finding = Finding(
        rule_id="PF005",
        severity=Severity.WARNING,
        path="src/app.py",
        line=1,
        message="Debug output 'print'",
        snippet="print(rows[0], '[bold red]x[/bold red]', [/])",
    )
    assert "| print(rows[0], '[bold red]x[/bold red]', [/])\n" in _render(_result(finding))


def test_long_lines_are_not_wrapped_in_a_narrow_terminal() -> None:
    finding = Finding(
        rule_id="PF005",
        severity=Severity.WARNING,
        path="src/app.py",
        line=1,
        message="Debug output 'print'",
        snippet="print(" + "x, " * 60 + ")",
    )
    lines = _render(_result(finding), width=40).splitlines()
    assert lines[2] == "         | print(" + "x, " * 60 + ")"


def test_colours_are_used_on_a_colour_terminal() -> None:
    stream = io.StringIO()
    console = Console(file=stream, force_terminal=True, color_system="standard", width=120)
    render_terminal(_result(SECRET), console)
    assert "\x1b[" in stream.getvalue()
