"""Gitignore-style glob matching for repository paths.

``fnmatch`` lets ``*`` cross directory separators and ``PurePath.match`` only
gained ``**`` in Python 3.13, so neither gives the behaviour people expect
from an ignore list. This module translates the familiar subset of gitignore
syntax into regular expressions.
"""

from __future__ import annotations

import re
from collections.abc import Iterable


def compile_glob(pattern: str) -> re.Pattern[str]:
    """Translate one glob into a regex that is matched against a whole path.

    * ``*`` and ``?`` stay inside one path segment; ``**`` crosses segments.
    * A pattern without a slash matches at any depth (``*.lock``).
    * A pattern with a slash, or a leading slash, is anchored at the root.
    * A pattern that matches a directory matches everything inside it.
    """
    body = pattern.rstrip("/")
    anchored = "/" in body
    body = body.lstrip("/")
    regex = "" if anchored else "(?:.*/)?"
    index = 0
    while index < len(body):
        char = body[index]
        if body.startswith("**/", index):
            regex += "(?:.*/)?"
            index += 3
        elif body.startswith("**", index):
            regex += ".*"
            index += 2
        elif char == "*":
            regex += "[^/]*"
            index += 1
        elif char == "?":
            regex += "[^/]"
            index += 1
        elif char == "[" and (end := body.find("]", index + 2)) != -1:
            members = body[index + 1 : end]
            negated = members.startswith(("!", "^"))
            regex += "[" + ("^" if negated else "") + _escape_class(members[negated:]) + "]"
            index = end + 1
        else:
            regex += re.escape(char)
            index += 1
    return re.compile(regex + r"(?:/.*)?\Z")


def _escape_class(members: str) -> str:
    """Escape what is special inside a character class, keeping ranges."""
    return members.replace("\\", "\\\\").replace("]", "\\]").replace("^", "\\^")


class GlobSet:
    """A compiled list of globs; a path matches if any glob matches it."""

    def __init__(self, patterns: Iterable[str]) -> None:
        self._regexes = tuple(compile_glob(pattern) for pattern in patterns)

    def matches(self, path: str) -> bool:
        """Match a repository-relative path written with forward slashes."""
        return any(regex.match(path) for regex in self._regexes)

    def __bool__(self) -> bool:
        return bool(self._regexes)
