"""PF009: leftover merge conflict markers."""

from __future__ import annotations

from collections.abc import Iterator

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.rules.base import Rule, RuleContext

_OURS = "<<<<<<<"
_THEIRS = ">>>>>>>"
_BASE = "|||||||"
_SEPARATOR = "======="


class MergeConflictRule(Rule):
    """Blocks conflict markers at the start of added lines."""

    id = "PF009"
    name = "merge-conflict-marker"
    description = "An added line is a leftover merge conflict marker."
    default_severity = Severity.ERROR
    fix = "Resolve the conflict, then delete the marker lines."

    def check_file(self, file: DiffFile, context: RuleContext) -> Iterator[Finding]:
        if file.is_binary:
            return
        added = list(file.added_lines)
        # "=======" on its own is also a Markdown or reStructuredText heading
        # underline. It only counts as a conflict separator when the same
        # change adds an opening or closing marker too.
        has_edge = any(_is_edge(line.content) for line in added)
        for line in added:
            if _is_edge(line.content) or (has_edge and _is_middle(line.content)):
                marker = line.content[: len(_OURS)]
                yield self.finding(file, f"Merge conflict marker '{marker}'", line=line)


def _starts_marker(content: str, marker: str) -> bool:
    """True if ``content`` is the marker alone or the marker plus a label."""
    return content == marker or content.startswith(marker + " ")


def _is_edge(content: str) -> bool:
    return _starts_marker(content, _OURS) or _starts_marker(content, _THEIRS)


def _is_middle(content: str) -> bool:
    return content.rstrip() == _SEPARATOR or _starts_marker(content, _BASE)
