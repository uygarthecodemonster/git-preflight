"""Immutable data model for a parsed unified diff.

Everything here is a frozen dataclass holding tuples, so a parsed diff can be
shared between rules, cached and compared without defensive copying.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum


class LineType(StrEnum):
    """How a line inside a hunk relates to the old and new file."""

    ADDED = "added"
    REMOVED = "removed"
    CONTEXT = "context"


class FileStatus(StrEnum):
    """What happened to a file in the diff."""

    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"
    RENAMED = "renamed"


@dataclass(frozen=True, slots=True)
class DiffLine:
    """One line of a hunk body.

    ``content`` excludes the leading ``+``/``-``/space marker and the line
    terminator. ``old_lineno`` is ``None`` for added lines and ``new_lineno``
    is ``None`` for removed lines.
    """

    line_type: LineType
    content: str
    old_lineno: int | None
    new_lineno: int | None
    no_newline_at_eof: bool = False

    @property
    def is_added(self) -> bool:
        return self.line_type is LineType.ADDED


@dataclass(frozen=True, slots=True)
class DiffHunk:
    """A contiguous block of changes.

    ``header`` is the raw ``@@ -1,2 +1,3 @@ section`` line that introduced it.
    """

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    header: str
    lines: tuple[DiffLine, ...] = ()

    @property
    def added_lines(self) -> tuple[DiffLine, ...]:
        return tuple(line for line in self.lines if line.is_added)


@dataclass(frozen=True, slots=True)
class DiffFile:
    """All changes to a single file.

    ``old_path`` is ``None`` for added files and ``new_path`` is ``None`` for
    deleted files. Paths always use forward slashes, as git prints them.
    """

    old_path: str | None
    new_path: str | None
    status: FileStatus
    is_binary: bool = False
    hunks: tuple[DiffHunk, ...] = ()
    old_mode: str | None = None
    new_mode: str | None = None

    @property
    def path(self) -> str:
        """The path to report findings against: the new one unless deleted."""
        path = self.new_path if self.new_path is not None else self.old_path
        if path is None:
            raise ValueError("a DiffFile needs at least one of old_path and new_path")
        return path

    @property
    def added_lines(self) -> Iterator[DiffLine]:
        """Every added line across all hunks, in file order."""
        for hunk in self.hunks:
            yield from hunk.added_lines

    @property
    def added_count(self) -> int:
        return sum(1 for _ in self.added_lines)

    @property
    def removed_count(self) -> int:
        return sum(
            1 for hunk in self.hunks for line in hunk.lines if line.line_type is LineType.REMOVED
        )
