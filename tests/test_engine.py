"""Tests for the engine that runs rules and applies configuration."""

from __future__ import annotations

from collections.abc import Iterator

from preflight.config import Config
from preflight.engine import run_rules
from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.rules import LineRule, Rule, RuleContext
from tests.helpers import added_file


class WordRule(LineRule):
    """Flags every added line that contains ``word``."""

    name = "word"
    description = "Line contains a word."
    default_severity = Severity.WARNING
    fix = "Remove the word."
    word = ""

    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        if self.word in line.content:
            yield self.finding(file, f"Found {self.word}", line=line)


class AlphaRule(WordRule):
    id = "PF901"
    word = "alpha"


class BetaRule(WordRule):
    id = "PF902"
    word = "beta"
    default_severity = Severity.ERROR


class ContextProbe(Rule):
    """Reports what the engine put in the context."""

    id = "PF903"
    name = "probe"
    description = "Reports the context."
    default_severity = Severity.INFO
    fix = "Nothing to fix."

    def check_file(self, file: DiffFile, context: RuleContext) -> Iterator[Finding]:
        size = context.file_sizes.get(file.path)
        yield self.finding(
            file,
            f"{len(context.files)} files, limit {context.max_file_size}, {size}"
            + (", tests included" if context.include_tests else ""),
        )


RULES: list[Rule] = [BetaRule(), AlphaRule()]


def _summary(findings: list[Finding]) -> list[tuple[str, int | None, str]]:
    return [(finding.path, finding.line, finding.rule_id) for finding in findings]


def test_no_files_no_findings() -> None:
    assert run_rules([], rules=RULES) == []


def test_every_rule_sees_every_file() -> None:
    files = [added_file("b.txt", ["alpha"]), added_file("a.txt", ["beta", "alpha beta"])]
    assert _summary(run_rules(files, rules=RULES)) == [
        ("a.txt", 1, "PF902"),
        ("a.txt", 2, "PF901"),
        ("a.txt", 2, "PF902"),
        ("b.txt", 1, "PF901"),
    ]


def test_result_order_does_not_depend_on_rule_order() -> None:
    files = [added_file("a.txt", ["alpha beta"])]
    assert run_rules(files, rules=RULES) == run_rules(files, rules=RULES[::-1])


def test_disabled_rules_do_not_run() -> None:
    files = [added_file("a.txt", ["alpha beta"])]
    config = Config(disable=frozenset({"PF902"}))
    assert _summary(run_rules(files, config, rules=RULES)) == [("a.txt", 1, "PF901")]


def test_severity_override_is_applied() -> None:
    files = [added_file("a.txt", ["alpha beta"])]
    config = Config(severity={"PF901": Severity.ERROR, "PF902": Severity.INFO})
    findings = run_rules(files, config, rules=RULES)
    assert [finding.severity for finding in findings] == [Severity.ERROR, Severity.INFO]


def test_default_severity_is_kept_without_an_override() -> None:
    findings = run_rules([added_file("a.txt", ["alpha beta"])], rules=RULES)
    assert [finding.severity for finding in findings] == [Severity.WARNING, Severity.ERROR]


def test_context_carries_files_sizes_and_the_size_limit() -> None:
    files = [added_file("a.txt", ["x"]), added_file("b.txt", ["y"])]
    config = Config(max_file_size_kb=1)
    findings = run_rules(files, config, file_sizes={"a.txt": 7}, rules=[ContextProbe()])
    assert [finding.message for finding in findings] == [
        "2 files, limit 1024, 7",
        "2 files, limit 1024, None",
    ]


def test_include_tests_reaches_the_rules() -> None:
    files = [added_file("a.txt", ["x"])]
    (finding,) = run_rules(files, include_tests=True, rules=[ContextProbe()])
    assert finding.message.endswith(", tests included")
    (finding,) = run_rules(files, rules=[ContextProbe()])
    assert not finding.message.endswith(", tests included")


def test_registered_rules_run_by_default() -> None:
    conflict = added_file("notes.txt", ["<<<<<<< HEAD", "=======", ">>>>>>> other"])
    assert {finding.rule_id for finding in run_rules([conflict])} == {"PF009"}


class TestIgnoredPaths:
    def test_ignored_files_are_not_checked(self) -> None:
        files = [added_file("vendor/lib.txt", ["alpha"]), added_file("src/app.txt", ["alpha"])]
        config = Config(ignore=("vendor/",))
        assert _summary(run_rules(files, config, rules=RULES)) == [("src/app.txt", 1, "PF901")]

    def test_any_ignore_glob_may_match(self) -> None:
        files = [added_file("a.lock", ["alpha"]), added_file("docs/b.txt", ["alpha"])]
        config = Config(ignore=("*.lock", "docs/**"))
        assert run_rules(files, config, rules=RULES) == []

    def test_ignored_files_stay_visible_in_the_context(self) -> None:
        files = [added_file("a.txt", ["x"]), added_file("vendor/b.txt", ["y"])]
        config = Config(ignore=("vendor/",))
        (finding,) = run_rules(files, config, rules=[ContextProbe()])
        assert finding.path == "a.txt"
        assert finding.message.startswith("2 files")


class TestInlineSuppression:
    def test_listed_rule_is_silenced_on_that_line_only(self) -> None:
        lines = ["alpha beta  # preflight: ignore[PF901]", "alpha"]
        findings = run_rules([added_file("a.txt", lines)], rules=RULES)
        assert _summary(findings) == [("a.txt", 1, "PF902"), ("a.txt", 2, "PF901")]

    def test_bare_directive_silences_every_rule(self) -> None:
        findings = run_rules(
            [added_file("a.txt", ["alpha beta  # preflight: ignore"])], rules=RULES
        )
        assert findings == []

    def test_file_level_findings_cannot_be_suppressed_inline(self) -> None:
        file = added_file("a.txt", ["x  # preflight: ignore"])
        assert len(run_rules([file], rules=[ContextProbe()])) == 1
