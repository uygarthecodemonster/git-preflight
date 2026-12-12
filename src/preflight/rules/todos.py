"""PF006: newly added TODO-style comments."""

from __future__ import annotations

import re
from collections.abc import Iterator

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.rules.base import LineRule
from preflight.rules.lexing import in_string, string_quotes

_WORDS = r"(?:TODO|FIXME|HACK|XXX)"
_MARKER = rf"\b(?P<marker>{_WORDS})\b"
# The hash, double slash, slash-star and HTML openers start a comment
# anywhere on a line. The others only do so at the start of a line; elsewhere
# they are operators or punctuation. A double slash after a colon is a URL.
_COMMENT_OPENER = re.compile(r"^\s*(?:\*|--|;|%|\"\"\"|''')|#|(?<!:)//|/\*|<!--")
# Inside a comment the marker has to come first, after any decoration, or be
# written as a label with a colon or an owner in brackets. A comment that
# only mentions the word is prose about markers, not a marker.
_LEADS_THE_COMMENT = re.compile(r"[\s*#/!-]*" + _MARKER)
_LABEL = re.compile(_MARKER + r"\s*[:(]")
# Prose files have no comment syntax, so a label that starts a line or a
# list item is accepted there as well.
_PROSE_LABEL = re.compile(r"\s*(?:[-*>]\s+)?" + _MARKER + r"\s*[:(]")


def find_marker(content: str, quotes: str) -> str | None:
    """Return the marker that ``content`` introduces, if it introduces one."""
    for opener in _COMMENT_OPENER.finditer(content):
        if in_string(content, opener.start(), quotes):
            # Comment syntax inside a string literal is data: a test that
            # feeds the scanner a comment, or a URL fragment.
            continue
        comment = content[opener.end() :]
        match = _LEADS_THE_COMMENT.match(comment) or _LABEL.search(comment)
        if match is not None:
            return match.group("marker")
        break  # The rest of the line is this comment; nothing in it opens another.
    match = _PROSE_LABEL.match(content)
    return match.group("marker") if match else None


class TodoRule(LineRule):
    """Warns about work-in-progress markers introduced by the change."""

    id = "PF006"
    name = "todo-comment"
    description = "An added line introduces a TODO, FIXME, HACK or XXX comment."
    default_severity = Severity.WARNING
    fix = "Finish the work, or link the comment to a tracked issue."

    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        marker = find_marker(line.content, string_quotes(file.path))
        if marker is not None:
            yield self.finding(file, f"New {marker} comment", line=line)
