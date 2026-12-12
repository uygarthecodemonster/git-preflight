"""Tests for PF006, the TODO comment rule."""

from __future__ import annotations

import pytest

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.rules import RuleContext
from preflight.rules.todos import TodoRule
from tests.helpers import added_file, binary_file, modified_file


def _run(file: DiffFile) -> list[Finding]:
    return list(TodoRule().check_file(file, RuleContext(files=(file,))))


@pytest.mark.parametrize(
    ("path", "line", "marker"),
    [
        ("app.py", "# TODO: handle retries", "TODO"),
        ("app.py", "x = compute()  # FIXME wrong for negatives", "FIXME"),
        ("app.py", "#TODO(sam): remove", "TODO"),
        ("app.py", '"""TODO: document this module."""', "TODO"),
        ("app.js", "// HACK: works around a browser bug", "HACK"),
        ("app.js", "/* XXX revisit */", "XXX"),
        ("app.js", " * TODO: describe the return value", "TODO"),
        ("app.js", "call(); // TODO", "TODO"),
        ("query.sql", "-- TODO: add an index", "TODO"),
        ("page.html", "<!-- FIXME: broken link -->", "FIXME"),
        ("setup.ini", "; TODO: tune this", "TODO"),
        ("paper.tex", "% TODO cite", "TODO"),
        ("README.md", "TODO: write the install section", "TODO"),
        ("README.md", "- TODO: add screenshots", "TODO"),
        ("NOTES.txt", "> FIXME (alex): confirm numbers", "FIXME"),
        ("app.py", "# FIXME first, then TODO", "FIXME"),
        ("app.py", "# slow for now, TODO: cache it", "TODO"),
        ("app.py", "x = 1  # temporary, FIXME(sam) before release", "FIXME"),
        ("app.js", "/** TODO describe */", "TODO"),
        ("lib.rs", "/// TODO: document", "TODO"),
        ("README.md", "## TODO", "TODO"),
        ("app.py", 'name = "x"  # TODO: rename', "TODO"),
        ("app.py", "label = 'it\\'s'  # FIXME: wording", "FIXME"),
        ("app.py", 'print("# not this")  # HACK: but this', "HACK"),
        ("notes.md", "Don't forget <!-- TODO: screenshots -->", "TODO"),
        ("main.rs", "fn show<'a>(v: &'a str) {} // TODO: remove", "TODO"),
        ("README.md", "- TODO: add screenshots # soon", "TODO"),
    ],
)
def test_flagged(path: str, line: str, marker: str) -> None:
    (finding,) = _run(added_file(path, [line]))
    assert finding.rule_id == "PF006"
    assert finding.severity is Severity.WARNING
    assert finding.message == f"New {marker} comment"
    assert finding.snippet == line.strip()


@pytest.mark.parametrize(
    ("path", "line"),
    [
        ("app.py", "TODO_ITEMS = load()"),
        ("app.py", "status = Status.TODO"),
        ("app.py", "# todo lowercase is prose"),
        ("app.py", "# see TODOS.md"),
        ("app.py", "# reports TODO, FIXME, HACK or XXX comments"),
        ("app.py", "x = scan()  # counts every TODO in the tree"),
        ("app.js", "// The linter flags a FIXME left in a comment."),
        ("rules.toml", "#   PF006  warning  An added line introduces a TODO comment."),
        ("test_scan.py", 'lines = ["x = 1  # TODO: tidy", "# FIXME: later"]'),
        ("test_scan.py", "source = '// HACK: quoted'"),
        ("web/app.js", "const sample = `/* XXX: quoted */`;"),
        ("web/app.js", 'const anchor = "https://example.com/docs#TODO: later";'),
        ("app.py", '# The rule accepts "# TODO fix this" but not a bare mention.'),
        ("app.py", 'mask = "XXX-XX-XXXX"'),
        ("app.py", "total = count * TODO"),
        ("app.py", 'log("done"); state = "TODO"'),
        ("app.js", 'const url = "https://example.com/TODO";'),
        ("app.js", "const label = 'FIXME';"),
        ("README.md", "The tracker reports TODO and FIXME comments."),
        ("README.md", "| PF006 | TODO comment |"),
        ("NOTES.txt", "Nothing to do here"),
    ],
)
def test_not_flagged(path: str, line: str) -> None:
    assert _run(added_file(path, [line])) == []


def test_only_added_lines_are_checked() -> None:
    file = modified_file("app.py", context=["# TODO: old"], removed=["# FIXME: gone"], added=["x"])
    assert _run(file) == []


def test_each_added_line_is_reported_once() -> None:
    file = added_file("app.py", ["# TODO: a", "x = 1", "# FIXME: b and TODO c"])
    assert [(finding.line, finding.message) for finding in _run(file)] == [
        (1, "New TODO comment"),
        (3, "New FIXME comment"),
    ]


def test_binary_files_are_skipped() -> None:
    assert _run(binary_file("app.py")) == []
