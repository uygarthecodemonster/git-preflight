"""State-machine parser for ``git diff`` output.

The parser reads the diff one line at a time and keeps an explicit state, so
the meaning of a line never depends on guessing from its text alone. That
matters because diff content can look exactly like diff syntax.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from preflight.models import DiffFile, FileStatus

_FILE_START = "diff --git "
_OLD_PATH = "--- "
_NEW_PATH = "+++ "
_DEV_NULL = "/dev/null"
# git's default prefixes plus the ones used by diff.mnemonicPrefix.
_PATH_PREFIXES = ("a/", "b/", "c/", "i/", "o/", "w/")


class _State(Enum):
    PREAMBLE = auto()  # before the first file header
    FILE_HEADER = auto()  # between "diff --git" and the first hunk


@dataclass
class _FileBuilder:
    """Mutable scratch space for the file currently being parsed."""

    old_path: str | None = None
    new_path: str | None = None

    def build(self) -> DiffFile:
        return DiffFile(
            old_path=self.old_path,
            new_path=self.new_path,
            status=FileStatus.MODIFIED,
        )


class _Parser:
    def __init__(self) -> None:
        self._files: list[DiffFile] = []
        self._file: _FileBuilder | None = None
        self._state = _State.PREAMBLE

    def feed(self, line: str) -> None:
        if line.startswith(_FILE_START):
            self._start_file(line)
        elif self._state is _State.FILE_HEADER:
            self._feed_file_header(line)

    def finish(self) -> list[DiffFile]:
        self._close_file()
        return self._files

    def _start_file(self, line: str) -> None:
        self._close_file()
        old_path, new_path = _split_git_header(line[len(_FILE_START) :])
        self._file = _FileBuilder(old_path=old_path, new_path=new_path)
        self._state = _State.FILE_HEADER

    def _close_file(self) -> None:
        if self._file is not None:
            self._files.append(self._file.build())
            self._file = None

    def _feed_file_header(self, line: str) -> None:
        assert self._file is not None
        if line.startswith(_OLD_PATH):
            self._file.old_path = _strip_prefix(line[len(_OLD_PATH) :])
        elif line.startswith(_NEW_PATH):
            self._file.new_path = _strip_prefix(line[len(_NEW_PATH) :])


def _strip_prefix(path: str) -> str | None:
    """Drop the ``a/``/``b/`` prefix; ``/dev/null`` means the side is absent."""
    if path == _DEV_NULL:
        return None
    if path.startswith(_PATH_PREFIXES):
        return path[2:]
    return path


def _split_git_header(rest: str) -> tuple[str | None, str | None]:
    """Split the ``a/<old> b/<new>`` part of a ``diff --git`` line.

    Unquoted paths may contain spaces, so splitting on whitespace is wrong.
    When both sides name the same file the two halves have equal length, so
    the separator is the space exactly in the middle. Otherwise the paths
    differ (a rename), and later ``rename from``/``rename to`` or ``---``/
    ``+++`` lines carry the authoritative values.
    """
    middle = len(rest) // 2
    if len(rest) % 2 == 1 and rest[middle] == " ":
        old, new = _strip_prefix(rest[:middle]), _strip_prefix(rest[middle + 1 :])
        if old == new:
            return old, new
    old_raw, separator, new_raw = rest.partition(" b/")
    if not separator:
        return _strip_prefix(rest), _strip_prefix(rest)
    return _strip_prefix(old_raw), new_raw


def parse_diff(text: str) -> list[DiffFile]:
    """Parse the output of ``git diff`` into structured files."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    parser = _Parser()
    for line in lines:
        parser.feed(line)
    return parser.finish()
