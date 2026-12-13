"""Runs the rules over a parsed diff and applies the configuration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from preflight.config import Config
from preflight.findings import Finding
from preflight.globs import GlobSet
from preflight.models import DiffFile
from preflight.rules import Rule, RuleContext, all_rules
from preflight.suppress import is_suppressed


def run_rules(
    files: Sequence[DiffFile],
    config: Config | None = None,
    *,
    file_sizes: Mapping[str, int] | None = None,
    rules: Sequence[Rule] | None = None,
    include_tests: bool = False,
) -> list[Finding]:
    """Check every file with every enabled rule.

    The result is sorted by path, line and rule ID, so the same diff always
    produces the same report regardless of rule registration order.
    ``include_tests`` lets the rules that skip test files check them too.
    """
    config = config or Config()
    enabled = [
        rule for rule in (all_rules() if rules is None else rules) if config.is_enabled(rule.id)
    ]
    context = RuleContext(
        files=tuple(files),
        max_file_size=config.max_file_size,
        file_sizes=file_sizes or {},
        include_tests=include_tests,
    )
    ignored = GlobSet(config.ignore)
    findings: list[Finding] = []
    for file in files:
        # An ignored file is not checked, but it stays in the context so
        # rules that relate files to each other still see the whole change.
        if ignored.matches(file.path):
            continue
        added = {line.new_lineno: line.content for line in file.added_lines}
        for rule in enabled:
            for finding in rule.check_file(file, context):
                if is_suppressed(added.get(finding.line, ""), rule.id):
                    continue
                severity = config.severity_for(rule.id, finding.severity)
                findings.append(replace(finding, severity=severity))
    return sorted(findings, key=lambda finding: finding.sort_key)
