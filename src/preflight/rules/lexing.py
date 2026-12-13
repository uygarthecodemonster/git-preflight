"""Just enough lexing to tell code from the text inside a string literal.

Rules look at one added line at a time. A debugger call or a comment marker
that sits inside a quoted string on that line is data, not code: tests,
error messages and documentation quote code all the time. This module
answers one question, "is this position inside a string that opened on this
line?", and nothing more. A string that began on an earlier line cannot be
seen from a single line, so that case is left to the caller to report.
"""

from __future__ import annotations

from pathlib import PurePosixPath

# In prose an apostrophe is punctuation ("don't"), so nothing is a quote.
_PROSE_EXTENSIONS = frozenset({"", ".md", ".markdown", ".rst", ".txt", ".adoc", ".tex"})
# Languages where a single quote delimits a character or a lifetime, which
# is either balanced on the line or never closed.
_DOUBLE_QUOTE_EXTENSIONS = frozenset(
    {".rs", ".java", ".kt", ".kts", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".swift", ".scala"}
)
_BACKTICK_EXTENSIONS = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"})


def string_quotes(path: str) -> str:
    """The characters that open a string literal in a file of this type."""
    extension = PurePosixPath(path).suffix.lower()
    if extension in _PROSE_EXTENSIONS:
        return ""
    if extension in _DOUBLE_QUOTE_EXTENSIONS:
        return '"'
    if extension == ".go":
        return '"`'
    if extension in _BACKTICK_EXTENSIONS:
        return "\"'`"
    return "\"'"


def in_string(text: str, position: int, quotes: str) -> bool:
    """True if ``position`` falls inside a string literal that opens on this line."""
    return bool(string_opener(text, position, quotes))


def string_opener(text: str, position: int, quotes: str) -> str:
    """The quote that opened the string ``position`` is in, or ``""`` outside strings."""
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
    return opener
