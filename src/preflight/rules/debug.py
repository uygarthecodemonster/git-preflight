"""PF004 and PF005: debugger statements and debug prints left in added code."""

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
    prints: tuple[str, ...] = ()
    quotes: str = "\"'"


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
        prints=(r"(?<![\w.])p?print\s*\(",),
    ),
    _Language(
        extensions=(".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"),
        comments=_C_STYLE_COMMENTS,
        debuggers=(r"(?:^|[;{}\s])debugger\s*(?:;|$)",),
        prints=(r"\bconsole\.(?:log|debug|info|trace|dir|table)\s*\(",),
        quotes="\"'`",
    ),
    _Language(
        extensions=(".rb",),
        comments=("#",),
        debuggers=(r"\bbinding\.(?:pry|irb|break)\b", r"^\s*(?:byebug|debugger)\s*$"),
        prints=(r"^\s*(?:puts|pp)(?=\s+\S)",),
    ),
    _Language(
        extensions=(".go",),
        comments=_C_STYLE_COMMENTS,
        debuggers=(r"\bruntime\.Breakpoint\s*\(",),
        prints=(r"\bfmt\.Print(?:ln|f)?\s*\(",),
        quotes='"`',
    ),
    _Language(
        extensions=(".php",),
        comments=("#", *_C_STYLE_COMMENTS),
        debuggers=(r"\bxdebug_break\s*\(",),
        prints=(r"(?<![\w.>:$])(?:var_dump|print_r|dd|dump)\s*\(",),
    ),
    _Language(
        extensions=(".java",),
        comments=_C_STYLE_COMMENTS,
        prints=(r"\bSystem\.(?:out|err)\.print(?:ln|f)?\s*\(", r"\.printStackTrace\s*\("),
    ),
    _Language(
        extensions=(".kt", ".kts"),
        comments=_C_STYLE_COMMENTS,
        prints=(r"(?<![\w.])println\s*\(",),
    ),
    _Language(
        extensions=(".rs",),
        comments=_C_STYLE_COMMENTS,
        prints=(r"\b(?:dbg|println|eprintln)!\s*\(",),
        # A single quote also starts a lifetime, which never closes.
        quotes='"',
    ),
    _Language(
        extensions=(".cs",),
        comments=_C_STYLE_COMMENTS,
        prints=(r"\b(?:Console|Debug)\.Write(?:Line)?\s*\(",),
    ),
    _Language(
        extensions=(".swift", ".dart"),
        comments=_C_STYLE_COMMENTS,
        prints=(r"(?<![\w.])(?:print|debugPrint|NSLog)\s*\(",),
    ),
)


def _compile(sources: tuple[str, ...]) -> re.Pattern[str] | None:
    return re.compile("|".join(f"(?:{source})" for source in sources)) if sources else None


def _extension(path: str) -> str:
    return PurePosixPath(path).suffix.lower()


def _in_string(text: str, position: int, quotes: str) -> bool:
    """True if ``position`` falls inside a string literal that opens on this line.

    A debugger call quoted in a test, a log message or a docstring one-liner is
    text, not a leftover. A string that began on an earlier line cannot be
    seen from a single added line, so that case is still reported.
    """
    opener = ""
    index = 0
    while index < position:
        char = text[index]
        if opener and char == "\\":
            index += 2
            continue
        if char == opener:
            opener = ""
        elif not opener and char in quotes:
            opener = char
        index += 1
    return bool(opener)


class _LeftoverRule(LineRule):
    """Matches per-language patterns on added lines that are not comments."""

    label: ClassVar[str]
    patterns: ClassVar[dict[str, re.Pattern[str]]]
    _comments: ClassVar[dict[str, tuple[str, ...]]] = {
        extension: language.comments for language in _LANGUAGES for extension in language.extensions
    }
    _quotes: ClassVar[dict[str, str]] = {
        extension: language.quotes for language in _LANGUAGES for extension in language.extensions
    }

    def applies_to(self, file: DiffFile) -> bool:
        return _extension(file.path) in self.patterns

    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        extension = _extension(file.path)
        if line.content.lstrip().startswith(self._comments[extension]):
            return
        quotes = self._quotes[extension]
        for match in self.patterns[extension].finditer(line.content):
            if _in_string(line.content, match.start(), quotes):
                continue
            call = match.group(0).strip(" \t;{}").removesuffix("(").strip()
            yield self.finding(file, f"{self.label} '{call}'", line=line)
            return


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


class DebugPrintRule(_LeftoverRule):
    """Warns about output calls that are usually temporary."""

    id = "PF005"
    name = "debug-print"
    description = "An added line prints debugging output."
    default_severity = Severity.WARNING
    fix = "Remove the call, or use the project's logger if the output should stay."
    label = "Debug output"
    patterns = _patterns("prints")
