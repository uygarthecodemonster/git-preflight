"""Tests for PF009, the merge conflict marker rule."""

from __future__ import annotations

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.rules.base import RuleContext
from preflight.rules.conflicts import MergeConflictRule
from tests.helpers import added_file, binary_file, modified_file

CONFLICT = [
    "def greet():",
    "<<<<<<< HEAD",
    "    return 'hello'",
    "=======",
    "    return 'hi'",
    ">>>>>>> feature/greeting",
]


def _run(file: DiffFile) -> list[Finding]:
    return list(MergeConflictRule().check_file(file, RuleContext(files=(file,))))


def test_all_three_markers_are_flagged() -> None:
    findings = _run(added_file("app.py", CONFLICT))
    assert [(finding.line, finding.snippet) for finding in findings] == [
        (2, "<<<<<<< HEAD"),
        (4, "======="),
        (6, ">>>>>>> feature/greeting"),
    ]
    assert all(finding.rule_id == "PF009" for finding in findings)
    assert all(finding.severity is Severity.ERROR for finding in findings)
    assert findings[0].message == "Merge conflict marker '<<<<<<<'"


def test_diff3_base_marker_is_flagged() -> None:
    lines = [*CONFLICT[:3], "||||||| merged common ancestors", "    return 'hey'", *CONFLICT[3:]]
    findings = _run(added_file("app.py", lines))
    assert [finding.line for finding in findings] == [2, 4, 6, 8]


def test_bare_markers_without_a_label_are_flagged() -> None:
    findings = _run(added_file("app.py", ["<<<<<<<", "a", "=======", "b", ">>>>>>>"]))
    assert [finding.line for finding in findings] == [1, 3, 5]


def test_heading_underline_alone_is_not_a_conflict() -> None:
    assert _run(added_file("README.rst", ["Install", "=======", "", "Run pip."])) == []


def test_markers_must_start_the_line() -> None:
    lines = ["    <<<<<<< HEAD", "echo '>>>>>>> done'", "x = '======='"]
    assert _run(added_file("app.py", lines)) == []


def test_longer_runs_are_not_markers() -> None:
    assert _run(added_file("notes.md", ["<<<<<<<<<<", "==========", ">>>>>>>>>>"])) == []


def test_markers_in_context_or_removed_lines_are_ignored() -> None:
    file = modified_file("app.py", context=["<<<<<<< HEAD"], removed=[">>>>>>> x"], added=["ok"])
    assert _run(file) == []


def test_binary_files_are_skipped() -> None:
    assert _run(binary_file("a.bin")) == []
