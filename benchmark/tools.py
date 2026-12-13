"""Runs each scanner on the staged benchmark repository.

Every tool runs with its default rules: no custom rules, no allowlist, no
baseline. Nothing contacts the network. A tool that is not installed is
skipped and reported as skipped. It never makes the benchmark fail.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmark.workspace import git_environment

SECRET_RULES = frozenset({"PF001", "PF002", "PF003"})
# Generous for the synthetic benchmark, where every tool is done in seconds.
TIMEOUT_SECONDS = 300.0


@dataclass(frozen=True, order=True)
class Location:
    """Where a tool reported a secret: a file and the lines the finding covers.

    Paths use forward slashes on every platform. Only the position is kept,
    never the text of the finding, so a result can be stored or printed
    without repeating a credential.
    """

    path: str
    line: int
    end_line: int

    @classmethod
    def at(cls, path: str, line: int, end_line: int | None = None) -> Location:
        last = line if end_line is None or end_line < line else end_line
        return cls(path.replace("\\", "/").removeprefix("./"), line, last)


@dataclass(frozen=True)
class ToolResult:
    """What one tool reported, or why it did not run."""

    name: str
    version: str | None = None
    command: str = ""
    flagged_paths: tuple[str, ...] | None = None
    skipped: str | None = None
    locations: tuple[Location, ...] = ()

    @property
    def ran(self) -> bool:
        return self.flagged_paths is not None


class ToolFailure(RuntimeError):
    """A tool ran but its output could not be used."""


def _run(
    command: Sequence[str], cwd: Path, timeout: float = TIMEOUT_SECONDS
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            list(command),
            cwd=cwd,
            env=git_environment(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ToolFailure(f"could not run {command[0]}: {error}") from error


def _load_json(text: str, tool: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ToolFailure(f"{tool} did not print valid JSON: {error}") from error


# --- git-preflight ---------------------------------------------------------


def _preflight_secrets(text: str, *, blocking_only: bool) -> list[dict[str, Any]]:
    report = _load_json(text, "preflight")
    return [
        finding
        for finding in report["findings"]
        if finding["rule_id"] in SECRET_RULES
        and (finding["severity"] == "error" or not blocking_only)
    ]


def parse_preflight(text: str, *, blocking_only: bool) -> list[str]:
    """Paths with a secret finding in preflight's JSON report."""
    findings = _preflight_secrets(text, blocking_only=blocking_only)
    return sorted({finding["path"] for finding in findings})


def locate_preflight(text: str, *, blocking_only: bool) -> list[Location]:
    """The file and line of every secret finding in preflight's JSON report."""
    findings = _preflight_secrets(text, blocking_only=blocking_only)
    return sorted(
        {Location.at(finding["path"], finding["line"]) for finding in findings if finding["line"]}
    )


PREFLIGHT_BLOCKING = "git-preflight (blocking findings)"
PREFLIGHT_ALL = "git-preflight (all findings)"
PREFLIGHT_WITH_TESTS = "git-preflight --include-tests (blocking findings)"
_INCLUDE_TESTS = "--include-tests"


def _preflight_report(
    repo: Path, timeout: float = TIMEOUT_SECONDS, *, include_tests: bool = False
) -> str:
    command = [sys.executable, "-m", "preflight", "check", "--format", "json"]
    if include_tests:
        command.append(_INCLUDE_TESTS)
    completed = _run(command, repo, timeout)
    if completed.returncode not in (0, 1):
        raise ToolFailure(f"preflight exited with {completed.returncode}: {completed.stderr}")
    return completed.stdout


def _preflight_result(
    report: str, *, blocking_only: bool, include_tests: bool = False
) -> ToolResult:
    if include_tests:
        name = PREFLIGHT_WITH_TESTS
    else:
        name = PREFLIGHT_BLOCKING if blocking_only else PREFLIGHT_ALL
    command = "preflight check --format json"
    return ToolResult(
        name=name,
        version=importlib.metadata.version("git-preflight"),
        command=f"{command} {_INCLUDE_TESTS}" if include_tests else command,
        flagged_paths=tuple(parse_preflight(report, blocking_only=blocking_only)),
        locations=tuple(locate_preflight(report, blocking_only=blocking_only)),
    )


def run_preflight(repo: Path, *, blocking_only: bool) -> ToolResult:
    """``preflight check`` on the staged changes.

    With ``blocking_only`` only findings that stop a commit are counted,
    which is what a developer experiences. Without it, warnings count too.
    """
    return _preflight_result(_preflight_report(repo), blocking_only=blocking_only)


def run_preflight_views(
    repo: Path, *, timeout: float = TIMEOUT_SECONDS
) -> tuple[ToolResult, ToolResult]:
    """Both views of one preflight run: blocking findings, then all findings.

    The two differ only in which findings of the same report are counted, so
    a large change does not have to be checked twice.
    """
    report = _preflight_report(repo, timeout)
    return (
        _preflight_result(report, blocking_only=True),
        _preflight_result(report, blocking_only=False),
    )


def run_preflight_with_tests(repo: Path, *, timeout: float = TIMEOUT_SECONDS) -> ToolResult:
    """Blocking findings of ``preflight check --include-tests``.

    By default PF002 and PF003 skip test files and fixtures. This is the
    same check with that opt-in flag, as a project that wants its tests
    checked would run it.
    """
    report = _preflight_report(repo, timeout, include_tests=True)
    return _preflight_result(report, blocking_only=True, include_tests=True)


# --- detect-secrets --------------------------------------------------------


def parse_detect_secrets(text: str) -> list[str]:
    """Paths with at least one finding in a detect-secrets baseline."""
    report = _load_json(text, "detect-secrets")
    return sorted(path for path, found in report.get("results", {}).items() if found)


def locate_detect_secrets(text: str) -> list[Location]:
    """The file and line of every finding in a detect-secrets baseline."""
    report = _load_json(text, "detect-secrets")
    return sorted(
        {
            Location.at(path, finding["line_number"])
            for path, found in report.get("results", {}).items()
            for finding in found
        }
    )


def run_detect_secrets(repo: Path, *, timeout: float = TIMEOUT_SECONDS) -> ToolResult:
    """``detect-secrets scan`` over the files git tracks, staged ones included.

    Online verification is switched off, which is the one departure from the
    tool's defaults. With it on, detect-secrets sends each candidate to the
    provider's API and drops the ones that are rejected. Every credential in
    the dataset is synthetic, so it would correctly drop them all and be
    scored as having missed them. Without verification the tool is judged on
    what it detects, and the benchmark needs no network.
    """
    name = "detect-secrets"
    if importlib.util.find_spec("detect_secrets") is None:
        return ToolResult(name, skipped="not installed (pip install detect-secrets)")
    command = [sys.executable, "-m", "detect_secrets", "scan", "--no-verify"]
    completed = _run(command, repo, timeout)
    if completed.returncode != 0:
        raise ToolFailure(f"detect-secrets exited with {completed.returncode}: {completed.stderr}")
    return ToolResult(
        name=name,
        version=importlib.metadata.version("detect-secrets"),
        command="detect-secrets scan --no-verify",
        flagged_paths=tuple(parse_detect_secrets(completed.stdout)),
        locations=tuple(locate_detect_secrets(completed.stdout)),
    )


# --- gitleaks --------------------------------------------------------------


def _gitleaks_findings(text: str) -> list[dict[str, Any]]:
    report = _load_json(text or "[]", "gitleaks")
    if not isinstance(report, list):
        raise ToolFailure("gitleaks report is not a list of findings")
    return report


def parse_gitleaks(text: str) -> list[str]:
    """Paths with at least one finding in a gitleaks JSON report."""
    return sorted({finding["File"] for finding in _gitleaks_findings(text)})


def locate_gitleaks(text: str) -> list[Location]:
    """The file and lines of every finding in a gitleaks JSON report."""
    return sorted(
        {
            Location.at(finding["File"], finding["StartLine"], finding.get("EndLine"))
            for finding in _gitleaks_findings(text)
        }
    )


def gitleaks_version(executable: str, repo: Path) -> str | None:
    completed = _run([executable, "version"], repo)
    return completed.stdout.strip().removeprefix("v") or None


def run_gitleaks(repo: Path, *, timeout: float = TIMEOUT_SECONDS) -> ToolResult:
    """gitleaks on the staged changes, the way its pre-commit hook runs it.

    Releases up to 8.18 call this ``protect --staged``; later ones call it
    ``git --pre-commit --staged`` and keep the old spelling as an alias. The
    old one is tried first, so both generations work.
    """
    name = "gitleaks"
    executable = shutil.which("gitleaks")
    if executable is None:
        return ToolResult(name, skipped="not installed (https://github.com/gitleaks/gitleaks)")
    with tempfile.TemporaryDirectory() as scratch:
        report = Path(scratch) / "gitleaks.json"
        options = ["--no-banner", "--report-format", "json", "--report-path", str(report)]
        options += ["--exit-code", "0"]
        variants = (["protect", "--staged"], ["git", "--pre-commit", "--staged"])
        errors: list[str] = []
        for variant in variants:
            completed = _run([executable, *variant, *options], repo, timeout)
            if completed.returncode == 0 and report.is_file():
                text = report.read_text(encoding="utf-8")
                return ToolResult(
                    name=name,
                    version=gitleaks_version(executable, repo),
                    command=f"gitleaks {' '.join(variant)}",
                    flagged_paths=tuple(parse_gitleaks(text)),
                    locations=tuple(locate_gitleaks(text)),
                )
            errors.append(completed.stderr.strip().splitlines()[-1] if completed.stderr else "?")
    raise ToolFailure(f"gitleaks could not scan the staged changes: {'; '.join(errors)}")


# --- all tools -------------------------------------------------------------

Runner = Callable[[Path], ToolResult]

RUNNERS: tuple[tuple[str, Runner], ...] = (
    (PREFLIGHT_BLOCKING, lambda repo: run_preflight(repo, blocking_only=True)),
    (PREFLIGHT_ALL, lambda repo: run_preflight(repo, blocking_only=False)),
    ("gitleaks", run_gitleaks),
    ("detect-secrets", run_detect_secrets),
)


def run_all(repo: Path, runners: Sequence[tuple[str, Runner]] = RUNNERS) -> list[ToolResult]:
    """Run every tool. A tool that fails is reported as skipped, with the reason."""
    results: list[ToolResult] = []
    for name, runner in runners:
        try:
            results.append(runner(repo))
        except ToolFailure as error:
            results.append(ToolResult(name, skipped=f"failed: {error}"))
    return results
