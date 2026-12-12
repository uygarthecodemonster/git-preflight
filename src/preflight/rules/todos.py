"""PF006: newly added TODO-style comments."""

from __future__ import annotations

import re
from collections.abc import Iterator

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.rules.base import LineRule

_WORDS = r"(?:TODO|FIXME|HACK|XXX)"
_MARKERS = rf"\b(?P<marker>{_WORDS})\b"
# "#", "//", "/*" and "<!--" open a comment anywhere on a line. The others
# are only comment openers at the start of a line; elsewhere they are
# operators or punctuation. "//" after a colon is a URL, not a comment.
_COMMENT_OPENER = r"(?:^\s*(?:\*|--|;|%|\"\"\"|''')|#|(?<!:)//|/\*|<!--)"
# Inside a comment the marker has to lead the text ("# TODO fix this") or be
# written as a label ("# slow, TODO: cache it"). A comment that only mentions
# the word, such as "# reports TODO and FIXME comments", is prose.
_LEADS_THE_COMMENT = r"[\s*#/!-]*"
_LABEL_LATER_ON = rf".*?(?=\b{_WORDS}\s*[:(])"
_AFTER_COMMENT_OPENER = _COMMENT_OPENER + f"(?:{_LEADS_THE_COMMENT}|{_LABEL_LATER_ON})" + _MARKERS
# In prose files there is no comment syntax, so "TODO: ..." at the start of
# a line or list item is accepted as well.
_LEADING_LABEL = r"^\s*(?:[-*>]\s+)?" + _MARKERS + r"\s*[:(]"
_PATTERN = re.compile(
    f"(?:{_AFTER_COMMENT_OPENER})|(?:{_LEADING_LABEL.replace('marker', 'label')})"
)


class TodoRule(LineRule):
    """Warns about work-in-progress markers introduced by the change."""

    id = "PF006"
    name = "todo-comment"
    description = "An added line introduces a TODO, FIXME, HACK or XXX comment."
    default_severity = Severity.WARNING
    fix = "Finish the work, or link the comment to a tracked issue."

    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        match = _PATTERN.search(line.content)
        if match is not None:
            marker = match.group("marker") or match.group("label")
            yield self.finding(file, f"New {marker} comment", line=line)
