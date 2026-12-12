"""State-machine parser for ``git diff`` output.

The parser reads the diff one line at a time and keeps an explicit state, so
the meaning of a line never depends on guessing from its text alone. That
matters because diff content can look exactly like diff syntax.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum, auto

from preflight.models import DiffFile, DiffHunk, DiffLine, FileStatus, LineType

_FILE_START = "diff --git "
_COMBINED_START = ("diff --cc ", "diff --combined ")
_OLD_PATH = "--- "
_NEW_PATH = "+++ "
_HUNK_START = "@@ -"
_HUNK_RANGE_END = " @@"
_NEW_FILE = "new file mode "
_DELETED_FILE = "deleted file mode "
_RENAME_FROM = "rename from "
_RENAME_TO = "rename to "
_COPY_TO = "copy to "
_OLD_MODE = "old mode "
_NEW_MODE = "new mode "
_INDEX = "index "
_BINARY_SUMMARY = "Binary files "
_NO_NEWLINE_MARKER = "\\"
_QUOTE = '"'
# C-style escapes git uses inside quoted paths, besides three-digit octal.
_SIMPLE_ESCAPES = {
    "a": 0x07,
    "b": 0x08,
    "f": 0x0C,
    "n": 0x0A,
    "r": 0x0D,
    "t": 0x09,
    "v": 0x0B,
    '"': 0x22,
    "\\": 0x5C,
}
_BINARY_PATCH = "GIT binary patch"
_DEV_NULL = "/dev/null"
# git's default prefixes plus the ones used by diff.mnemonicPrefix.
_PATH_PREFIXES = ("a/", "b/", "c/", "i/", "o/", "w/")
# An empty marker is a blank context line whose single space was stripped,
# which happens when a diff passes through an editor or a mail client.
_BODY_MARKERS = {
    "+": LineType.ADDED,
    "-": LineType.REMOVED,
    " ": LineType.CONTEXT,
    "": LineType.CONTEXT,
}


class DiffParseError(ValueError):
    """Raised when the input is not something ``git diff`` would print."""


class _State(Enum):
    PREAMBLE = auto()  # before the first file header
    FILE_HEADER = auto()  # inside a file, outside any hunk body
    HUNK = auto()  # inside a hunk body
    BINARY_PATCH = auto()  # inside the base85 payload of a binary patch


@dataclass
class _HunkBuilder:
    """Mutable scratch space for the hunk currently being parsed."""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    header: str
    lines: list[DiffLine] = field(default_factory=list)
    old_seen: int = 0
    new_seen: int = 0

    @property
    def is_complete(self) -> bool:
        """True once the body holds as many lines as the header announced."""
        return self.old_seen >= self.old_count and self.new_seen >= self.new_count

    def add(self, line_type: LineType, content: str) -> None:
        old_lineno = new_lineno = None
        if line_type is not LineType.ADDED:
            old_lineno = self.old_start + self.old_seen
            self.old_seen += 1
        if line_type is not LineType.REMOVED:
            new_lineno = self.new_start + self.new_seen
            self.new_seen += 1
        self.lines.append(DiffLine(line_type, content, old_lineno, new_lineno))

    def mark_no_newline(self) -> None:
        """Apply a ``\\ No newline at end of file`` marker to the previous line."""
        if self.lines:
            self.lines[-1] = replace(self.lines[-1], no_newline_at_eof=True)

    def build(self) -> DiffHunk:
        return DiffHunk(
            old_start=self.old_start,
            old_count=self.old_count,
            new_start=self.new_start,
            new_count=self.new_count,
            header=self.header,
            lines=tuple(self.lines),
        )


@dataclass
class _FileBuilder:
    """Mutable scratch space for the file currently being parsed."""

    old_path: str | None = None
    new_path: str | None = None
    is_new: bool = False
    is_deleted: bool = False
    is_renamed: bool = False
    is_binary: bool = False
    old_mode: str | None = None
    new_mode: str | None = None
    hunks: list[DiffHunk] = field(default_factory=list)

    @property
    def status(self) -> FileStatus:
        if self.is_new:
            return FileStatus.ADDED
        if self.is_deleted:
            return FileStatus.DELETED
        if self.is_renamed:
            return FileStatus.RENAMED
        return FileStatus.MODIFIED

    def build(self) -> DiffFile:
        status = self.status
        return DiffFile(
            old_path=None if status is FileStatus.ADDED else self.old_path,
            new_path=None if status is FileStatus.DELETED else self.new_path,
            status=status,
            is_binary=self.is_binary,
            hunks=tuple(self.hunks),
            old_mode=self.old_mode,
            new_mode=self.new_mode,
        )


class _Parser:
    def __init__(self) -> None:
        self._files: list[DiffFile] = []
        self._file: _FileBuilder | None = None
        self._hunk: _HunkBuilder | None = None
        self._state = _State.PREAMBLE

    def feed(self, line: str) -> None:
        if self._state is _State.HUNK and self._feed_hunk_body(line):
            return
        if line.startswith(_FILE_START):
            self._start_file(line)
        elif line.startswith(_COMBINED_START):
            # A combined diff describes an unresolved merge against several
            # parents. It has no single "added" side, so it is skipped.
            self._close_file()
            self._state = _State.PREAMBLE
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
        self._close_hunk()
        if self._file is not None:
            self._files.append(self._file.build())
            self._file = None

    def _feed_file_header(self, line: str) -> None:
        assert self._file is not None
        if line.startswith(_HUNK_START):
            self._hunk = _parse_hunk_header(line)
            self._state = _State.HUNK
        elif self._file.hunks:
            # Path lines only exist before the first hunk. After it, a line
            # starting with "--- " is removed content, not a header.
            return
        elif line.startswith(_OLD_PATH):
            self._set_old_path(_parse_patch_path(line[len(_OLD_PATH) :]))
        elif line.startswith(_NEW_PATH):
            self._set_new_path(_parse_patch_path(line[len(_NEW_PATH) :]))
        elif line.startswith(_NEW_FILE):
            self._file.is_new = True
            self._file.new_mode = line[len(_NEW_FILE) :]
        elif line.startswith(_DELETED_FILE):
            self._file.is_deleted = True
            self._file.old_mode = line[len(_DELETED_FILE) :]
        elif line.startswith(_OLD_MODE):
            self._file.old_mode = line[len(_OLD_MODE) :]
        elif line.startswith(_NEW_MODE):
            self._file.new_mode = line[len(_NEW_MODE) :]
        elif line.startswith(_INDEX):
            self._set_unchanged_mode(line)
        elif line.startswith(_RENAME_FROM):
            self._file.is_renamed = True
            self._file.old_path = _unquote(line[len(_RENAME_FROM) :])
        elif line.startswith(_RENAME_TO):
            self._file.is_renamed = True
            self._file.new_path = _unquote(line[len(_RENAME_TO) :])
        elif line.startswith(_COPY_TO):
            # A copy leaves its source untouched, so the target is a new file.
            self._file.is_new = True
            self._file.new_path = _unquote(line[len(_COPY_TO) :])
        elif line.startswith(_BINARY_SUMMARY) and line.endswith(" differ"):
            self._file.is_binary = True
        elif line == _BINARY_PATCH:
            # The payload is opaque base85 text. Skip it until the next file
            # so none of it can be mistaken for a header.
            self._file.is_binary = True
            self._state = _State.BINARY_PATCH

    def _set_unchanged_mode(self, line: str) -> None:
        """Read the mode from ``index <old>..<new> <mode>``.

        git prints the mode there only when it is the same on both sides.
        """
        assert self._file is not None
        _, _, mode = line[len(_INDEX) :].partition(" ")
        if mode:
            self._file.old_mode = self._file.new_mode = mode

    def _set_old_path(self, path: str | None) -> None:
        """Record the ``---`` path; ``/dev/null`` there means a new file."""
        assert self._file is not None
        if path is None:
            self._file.is_new = True
        else:
            self._file.old_path = path

    def _set_new_path(self, path: str | None) -> None:
        """Record the ``+++`` path; ``/dev/null`` there means a deletion."""
        assert self._file is not None
        if path is None:
            self._file.is_deleted = True
        else:
            self._file.new_path = path

    def _feed_hunk_body(self, line: str) -> bool:
        """Consume one body line. Return False if the hunk ended before it.

        The header says how many lines the body has, so the parser counts
        instead of guessing. A body line reading ``--- a/x`` is removed
        content here, never a file header.
        """
        assert self._hunk is not None
        marker = line[:1]
        if marker == _NO_NEWLINE_MARKER:
            # Not a content line: it annotates the line before it and does
            # not count towards the hunk length.
            self._hunk.mark_no_newline()
            return True
        line_type = _BODY_MARKERS.get(marker)
        if self._hunk.is_complete or line_type is None:
            self._close_hunk()
            return False
        self._hunk.add(line_type, line[1:])
        return True

    def _close_hunk(self) -> None:
        if self._hunk is not None:
            assert self._file is not None
            self._file.hunks.append(self._hunk.build())
            self._hunk = None
            self._state = _State.FILE_HEADER


def _parse_hunk_header(line: str) -> _HunkBuilder:
    """Parse ``@@ -<old>[,<count>] +<new>[,<count>] @@[ <section>]``."""
    end = line.find(_HUNK_RANGE_END, len(_HUNK_START))
    if end == -1:
        raise DiffParseError(f"malformed hunk header: {line!r}")
    old_range, separator, new_range = line[len(_HUNK_START) : end].partition(" +")
    if not separator:
        raise DiffParseError(f"malformed hunk header: {line!r}")
    old_start, old_count = _parse_range(old_range, line)
    new_start, new_count = _parse_range(new_range, line)
    return _HunkBuilder(
        old_start=old_start,
        old_count=old_count,
        new_start=new_start,
        new_count=new_count,
        header=line,
    )


def _parse_range(text: str, line: str) -> tuple[int, int]:
    """Parse ``<start>[,<count>]``; git omits the count when it is 1."""
    start, separator, count = text.partition(",")
    if not _is_number(start) or (separator and not _is_number(count)):
        raise DiffParseError(f"malformed hunk range {text!r} in: {line!r}")
    return int(start), int(count) if separator else 1


def _is_number(text: str) -> bool:
    return text.isascii() and text.isdigit()


def _strip_prefix(path: str) -> str | None:
    """Drop the ``a/``/``b/`` prefix; ``/dev/null`` means the side is absent."""
    if path == _DEV_NULL:
        return None
    if path.startswith(_PATH_PREFIXES):
        return path[2:]
    return path


def _unquote(text: str) -> str:
    """Decode a path that git wrapped in double quotes; pass others through.

    git quotes a path when it holds a quote, a backslash, a control character
    or (with the default ``core.quotePath``) a non-ASCII byte. Non-ASCII bytes
    are written as octal escapes of the UTF-8 encoding, so the escapes are
    collected as bytes and decoded together.
    """
    if len(text) < 2 or not (text.startswith(_QUOTE) and text.endswith(_QUOTE)):
        return text
    body = text[1:-1]
    raw = bytearray()
    index = 0
    while index < len(body):
        char = body[index]
        index += 1
        if char != "\\" or index == len(body):
            raw += char.encode("utf-8")
            continue
        escape = body[index]
        if escape in _SIMPLE_ESCAPES:
            raw.append(_SIMPLE_ESCAPES[escape])
            index += 1
        elif _is_octal(body[index : index + 3]):
            raw.append(int(body[index : index + 3], 8) & 0xFF)
            index += 3
        else:
            raw += b"\\"
    return raw.decode("utf-8", errors="replace")


def _is_octal(text: str) -> bool:
    return len(text) == 3 and all(char in "01234567" for char in text)


def _parse_patch_path(raw: str) -> str | None:
    """Parse the path of a ``---`` or ``+++`` line.

    git appends a tab to a path that contains spaces, quoted or not, and
    plain ``diff -u`` appends a tab and a timestamp. A quoted path ends at
    its closing quote. An unquoted one ends at the first tab, because a real
    tab in the path would have forced quoting.
    """
    if raw.startswith(_QUOTE):
        return _strip_prefix(_unquote(raw[: _end_of_quoted(raw)]))
    return _strip_prefix(raw.partition("\t")[0])


def _end_of_quoted(text: str) -> int:
    """Return the index just past the closing quote of a leading quoted token."""
    index = 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
        elif text[index] == _QUOTE:
            return index + 1
        else:
            index += 1
    return len(text)


def _split_git_header(rest: str) -> tuple[str | None, str | None]:
    """Split the ``a/<old> b/<new>`` part of a ``diff --git`` line.

    Unquoted paths may contain spaces, so splitting on whitespace is wrong.
    When both sides name the same file the two halves have equal length, so
    the separator is the space exactly in the middle. Otherwise the paths
    differ (a rename), and later ``rename from``/``rename to`` or ``---``/
    ``+++`` lines carry the authoritative values.

    Either side may be quoted independently. A quoted side has an explicit
    end, and an unquoted side cannot contain a quote, so the first quote
    always marks a token boundary.
    """
    if rest.startswith(_QUOTE):
        end = _end_of_quoted(rest)
        old = _strip_prefix(_unquote(rest[:end]))
        new_raw = rest[end + 1 :]
        return old, _strip_prefix(_unquote(new_raw)) if new_raw else old
    if rest.endswith(_QUOTE):
        start = rest.index(_QUOTE)
        return _strip_prefix(rest[: start - 1]), _strip_prefix(_unquote(rest[start:]))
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
    """Parse the output of ``git diff`` into structured files.

    Lines are split on ``\\n`` only. ``str.splitlines`` would also split on
    form feeds, vertical tabs and Unicode separators, which are legal inside
    a source line and would corrupt both content and line numbers.

    One trailing ``\\r`` is dropped from every line. It is there either
    because the file itself uses CRLF or because the diff travelled through
    something that rewrote line endings, and in both cases it is part of the
    line terminator rather than of the content.
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    parser = _Parser()
    for line in lines:
        parser.feed(line.removesuffix("\r"))
    return parser.finish()
