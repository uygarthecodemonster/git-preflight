"""Human-readable report for the terminal."""

from __future__ import annotations

from itertools import groupby

from rich.console import Console
from rich.text import Text

from preflight.findings import Finding, Severity
from preflight.runner import CheckResult

_BADGES = {
    Severity.ERROR: ("ERROR", "bold white on red"),
    Severity.WARNING: ("WARN ", "bold black on yellow"),
    Severity.INFO: ("INFO ", "bold white on blue"),
}
_INDENT = " " * 9


def render_terminal(result: CheckResult, console: Console) -> None:
    """Print findings grouped by file, followed by a one-line summary.

    Everything is printed as :class:`rich.text.Text`, never as markup, so
    square brackets in a code snippet are shown as they are. The frame uses
    ASCII only; legacy Windows consoles cannot encode box-drawing characters.
    """
    for path, findings in groupby(result.findings, key=lambda finding: finding.path):
        _print(console, Text(path, style="bold underline"))
        for finding in findings:
            _print_finding(console, finding)
        _print(console, Text())
    _print(console, _summary(result))


def _print(console: Console, text: Text) -> None:
    # soft_wrap keeps one finding on one line whatever the terminal width,
    # which makes the output stable when it is piped or captured.
    console.print(text, soft_wrap=True, highlight=False)


def _print_finding(console: Console, finding: Finding) -> None:
    label, style = _BADGES[finding.severity]
    location = str(finding.line) if finding.line is not None else "-"
    _print(
        console,
        Text.assemble(
            (f"{location:>7}", "dim"),
            "  ",
            (f" {label}", style),
            "  ",
            (finding.rule_id, "bold"),
            "  ",
            finding.message,
        ),
    )
    if finding.snippet:
        _print(console, Text.assemble(_INDENT, ("| ", "dim"), (finding.snippet, "cyan")))
    if finding.fix:
        _print(console, Text.assemble(_INDENT, ("fix: ", "dim"), finding.fix))


def _summary(result: CheckResult) -> Text:
    scope = result.source.description
    total_files = len(result.files)
    if total_files == 0:
        return Text(f"preflight: nothing to check, no {scope}.", style="dim")
    if not result.findings:
        text = f"preflight: no problems in {_plural(total_files, 'changed file')} ({scope})."
        return Text(text, style="bold green")
    parts = [
        _plural(result.count(severity), severity.value)
        for severity in Severity
        if result.count(severity)
    ]
    affected = len({finding.path for finding in result.findings})
    text = (
        f"preflight: {_plural(len(result.findings), 'problem')} ({', '.join(parts)}) "
        f"in {affected} of {_plural(total_files, 'changed file')} ({scope})."
    )
    return Text(text, style="bold red" if result.count(Severity.ERROR) else "bold yellow")


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"
