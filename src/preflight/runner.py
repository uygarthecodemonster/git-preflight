"""Ties the pipeline together: git diff, parser, rules, result."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from preflight.config import load_config
from preflight.engine import run_rules
from preflight.findings import Finding, Severity
from preflight.git import DiffSource, file_sizes, read_diff, repo_root
from preflight.models import DiffFile
from preflight.parser import parse_diff


@dataclass(frozen=True)
class CheckResult:
    """The outcome of one run, ready to be rendered in any format."""

    source: DiffSource
    files: tuple[DiffFile, ...]
    findings: tuple[Finding, ...]

    def count(self, severity: Severity) -> int:
        return sum(1 for finding in self.findings if finding.severity is severity)

    def is_blocking(self, *, strict: bool = False) -> bool:
        """True if the change must not go ahead.

        Errors always block. Warnings block only in strict mode.
        """
        if self.count(Severity.ERROR):
            return True
        return strict and self.count(Severity.WARNING) > 0

    def only_errors(self) -> CheckResult:
        """The same result with everything but the errors dropped."""
        errors = tuple(finding for finding in self.findings if finding.is_blocking)
        return CheckResult(self.source, self.files, errors)


def run_check(
    cwd: Path,
    source: DiffSource,
    *,
    config_path: Path | None = None,
    include_tests: bool = False,
) -> CheckResult:
    """Check the changes selected by ``source`` in the repository at ``cwd``."""
    root = repo_root(cwd)
    config = load_config(root, config_path)
    files = parse_diff(read_diff(root, source))
    sizes = file_sizes(root, (file.new_path for file in files if file.new_path), source)
    findings = run_rules(files, config, file_sizes=sizes, include_tests=include_tests)
    return CheckResult(source=source, files=tuple(files), findings=tuple(findings))
