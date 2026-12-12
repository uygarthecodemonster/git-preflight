"""Tests for the rule base classes."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.parser import parse_diff
from preflight.rules.base import DEFAULT_MAX_FILE_SIZE, LineRule, Rule, RuleContext
from tests.helpers import added_file, modified_file


class ShoutRule(LineRule):
    """Flags lines written in capitals. Exists only for these tests."""

    id = "PF999"
    name = "shouting"
    description = "Line is written in capitals."
    default_severity = Severity.WARNING
    fix = "Use lower case."

    def applies_to(self, file: DiffFile) -> bool:
        return file.path.endswith(".txt")

    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        if line.content.isupper():
            yield self.finding(file, "Shouting", line=line)


def _run(rule: Rule, file: DiffFile) -> list[Finding]:
    return list(rule.check_file(file, RuleContext(files=(file,))))


def test_rule_cannot_be_instantiated_without_check_file() -> None:
    with pytest.raises(TypeError, match="abstract"):
        Rule()  # type: ignore[abstract]


def test_context_defaults() -> None:
    context = RuleContext()
    assert context.files == ()
    assert context.max_file_size == DEFAULT_MAX_FILE_SIZE == 512_000
    assert context.file_sizes == {}


def test_finding_carries_the_rule_identity_and_line() -> None:
    file = added_file("notes.txt", ["quiet", "  LOUD  "])
    (finding,) = _run(ShoutRule(), file)
    assert finding == Finding(
        rule_id="PF999",
        severity=Severity.WARNING,
        path="notes.txt",
        line=2,
        message="Shouting",
        snippet="LOUD",
        fix="Use lower case.",
    )


def test_line_rule_only_sees_added_lines() -> None:
    file = modified_file("notes.txt", context=["CONTEXT"], removed=["REMOVED"], added=["ADDED"])
    assert [finding.snippet for finding in _run(ShoutRule(), file)] == ["ADDED"]


def test_line_rule_honours_applies_to() -> None:
    assert _run(ShoutRule(), added_file("notes.md", ["LOUD"])) == []


def test_line_rule_skips_binary_files() -> None:
    diff = (
        "diff --git a/a.txt b/a.txt\nnew file mode 100644\n"
        "Binary files /dev/null and b/a.txt differ\n"
    )
    (file,) = parse_diff(diff)
    assert _run(ShoutRule(), file) == []


def test_file_level_finding_has_no_line_or_snippet() -> None:
    file = added_file("notes.txt", ["x"])
    finding = ShoutRule().finding(file, "Whole file")
    assert finding.line is None
    assert finding.snippet is None


def test_explicit_snippet_replaces_the_line_content() -> None:
    file = added_file("notes.txt", ["SECRET VALUE"])
    (line,) = file.added_lines
    finding = ShoutRule().finding(file, "Shouting", line=line, snippet="SECRET ****")
    assert finding.snippet == "SECRET ****"


def test_long_snippets_are_clipped() -> None:
    file = added_file("notes.txt", ["A" * 500])
    (finding,) = _run(ShoutRule(), file)
    assert finding.snippet is not None
    assert len(finding.snippet) == 200
    assert finding.snippet.endswith("…")
