"""PF007 and PF008: files that are too large or are unexpected binaries."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import PurePosixPath

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, FileStatus
from preflight.rules.base import Rule, RuleContext

_KB = 1024
_MB = 1024 * 1024
# Binary formats that are normally committed on purpose. Anything else that
# git considers binary is more likely a build product or a stray download.
_EXPECTED_BINARY_EXTENSIONS = frozenset(
    {
        # images
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".tiff", ".avif",
        # fonts
        ".woff", ".woff2", ".ttf", ".otf", ".eot",
        # documents and media
        ".pdf", ".mp3", ".mp4", ".wav", ".ogg", ".webm",
    }
)  # fmt: skip


class LargeFileRule(Rule):
    """Blocks added or modified files above the configured size."""

    id = "PF007"
    name = "large-file"
    description = "A changed file is larger than the configured limit."
    default_severity = Severity.ERROR
    fix = "Store the file outside the repository, use Git LFS, or raise max_file_size_kb."

    def check_file(self, file: DiffFile, context: RuleContext) -> Iterator[Finding]:
        # A deletion shrinks the repository and a rename does not change the
        # content, so neither is the author adding weight.
        if file.status in (FileStatus.DELETED, FileStatus.RENAMED):
            return
        size = context.file_sizes.get(file.path)
        if size is None:
            size = _size_from_diff(file)
        if size is not None and size > context.max_file_size:
            limit = format_size(context.max_file_size)
            yield self.finding(file, f"File is {format_size(size)}, over the {limit} limit")


def _size_from_diff(file: DiffFile) -> int | None:
    """Fallback when git was not asked: a new text file is its added lines."""
    if file.status is not FileStatus.ADDED or file.is_binary:
        return None
    return sum(
        len(line.content.encode("utf-8")) + (0 if line.no_newline_at_eof else 1)
        for line in file.added_lines
    )


def format_size(size: int) -> str:
    """Render a byte count the way people say it: ``12 KB``, ``1.5 MB``."""
    if size < _KB:
        return f"{size} B"
    if size < _MB:
        return f"{size / _KB:.0f} KB"
    return f"{size / _MB:.1f} MB"


class BinaryArtifactRule(Rule):
    """Warns when a change adds a binary that is not a recognised asset."""

    id = "PF008"
    name = "binary-artifact"
    description = "A new binary file is not a recognised asset type."
    default_severity = Severity.WARNING
    fix = "Remove the build artifact and add it to .gitignore, or ignore the path in the config."

    def check_file(self, file: DiffFile, context: RuleContext) -> Iterator[Finding]:
        if not file.is_binary or file.status is not FileStatus.ADDED:
            return
        extension = PurePosixPath(file.path).suffix.lower()
        if extension not in _EXPECTED_BINARY_EXTENSIONS:
            kind = f"'{extension}' file" if extension else "file without an extension"
            yield self.finding(file, f"Unexpected binary {kind} added")
