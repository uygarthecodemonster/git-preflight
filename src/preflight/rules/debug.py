"""PF004: debugger statements left in added code."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import ClassVar

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.rules.base import LineRule

_C_STYLE_COMMENTS = ("//", "/*", "*")


@dataclass(frozen=True)
class _Language:
    """What a debug leftover looks like in one family of file types."""

    extensions: tuple[str, ...]
    comments: tuple[str, ...]
    debuggers: tuple[str, ...] = ()


_LANGUAGES = (
    _Language(
        extensions=(".py",),
        comments=("#",),
        debuggers=(
            r"(?<![\w.])breakpoint\s*\(",
            r"\b(?:i?pdb|pudb)\.set_trace\s*\(",
            r"^\s*import\s+(?:i?pdb|pudb)\b",
            r"^\s*from\s+(?:i?pdb|pudb)\s+import\b",
        ),
    ),
    _Language(
        extensions=(".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"),
        comments=_C_STYLE_COMMENTS,
        debuggers=(r"(?:^|[;{}\s])debugger\s*(?:;|$)",),
    ),
    _Language(
        extensions=(".rb",),
        comments=("#",),
        debuggers=(r"\bbinding\.(?:pry|irb|break)\b", r"^\s*(?:byebug|debugger)\s*$"),
    ),
    _Language(
        extensions=(".go",),
        comments=_C_STYLE_COMMENTS,
        debuggers=(r"\bruntime\.Breakpoint\s*\(",),
    ),
    _Language(
        extensions=(".php",),
        comments=("#", *_C_STYLE_COMMENTS),
        debuggers=(r"\bxdebug_break\s*\(",),
    ),
)


def _compile(sources: tuple[str, ...]) -> re.Pattern[str] | None:
    return re.compile("|".join(f"(?:{source})" for source in sources)) if sources else None


def _extension(path: str) -> str:
    return PurePosixPath(path).suffix.lower()


class _LeftoverRule(LineRule):
    """Matches per-language patterns on added lines that are not comments."""

    label: ClassVar[str]
    patterns: ClassVar[dict[str, re.Pattern[str]]]
    _comments: ClassVar[dict[str, tuple[str, ...]]] = {
        extension: language.comments for language in _LANGUAGES for extension in language.extensions
    }

    def applies_to(self, file: DiffFile) -> bool:
        return _extension(file.path) in self.patterns

    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        extension = _extension(file.path)
        if line.content.lstrip().startswith(self._comments[extension]):
            return
        match = self.patterns[extension].search(line.content)
        if match is not None:
            call = match.group(0).strip(" \t;{}").removesuffix("(").strip()
            yield self.finding(file, f"{self.label} '{call}'", line=line)


def _patterns(attribute: str) -> dict[str, re.Pattern[str]]:
    table: dict[str, re.Pattern[str]] = {}
    for language in _LANGUAGES:
        pattern = _compile(getattr(language, attribute))
        if pattern is not None:
            table.update(dict.fromkeys(language.extensions, pattern))
    return table


class DebuggerRule(_LeftoverRule):
    """Blocks statements that stop the program and wait for a developer."""

    id = "PF004"
    name = "debugger-statement"
    description = "An added line stops execution in an interactive debugger."
    default_severity = Severity.ERROR
    fix = "Remove the debugger statement before committing."
    label = "Debugger statement"
    patterns = _patterns("debuggers")
