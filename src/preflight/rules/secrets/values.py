"""Helpers that reason about a candidate secret value."""

from __future__ import annotations

import math
import re
from collections import Counter
from itertools import pairwise

_VISIBLE_PREFIX = 4
_MASK = "****"

# Words people type where a secret should go.
_PLACEHOLDER_WORDS = (
    "example", "placeholder", "changeme", "change_me", "change-me", "replace",
    "dummy", "fake", "sample", "redacted", "your", "insert", "foobar", "xxxx",
    "****", "....",
)  # fmt: skip
# Syntax that refers to a value defined elsewhere instead of containing one.
_TEMPLATE_MARKERS = ("${", "{{", "}}", "%s", "%(", "<%", "#{")
# Throwaway credentials of local development setups.
_COMMON_DEV_VALUES = frozenset(
    {
        "password", "passwd", "pass", "secret", "admin", "root", "guest", "user",
        "test", "postgres", "mysql", "redis", "mongo", "rabbitmq", "docker",
        "localhost", "none", "null",
    }
)  # fmt: skip
_REPEATED_CHARACTER = re.compile(r"(.)\1{5,}")
# A Windows batch variable: ``%RANDOM%``, ``%DB_PASSWORD%``. In a run of
# percent escapes such as ``%C3%B1`` (``ñ`` in a URL), ``%C3%`` has the same
# shape, so a two-digit hex name next to another escape is not a variable.
_BATCH_VARIABLE = re.compile(
    r"(?<!%[0-9A-Fa-f]{2})%(?![0-9A-Fa-f]{2}%[0-9A-Fa-f]{2})[A-Za-z_][A-Za-z0-9_]*%"
)
_SEQUENCE_LENGTH = 6
_MIN_LENGTH_FOR_ENTROPY = 12
_MIN_SECRET_ENTROPY = 2.5


def redact(secret: str) -> str:
    """Mask a secret, keeping a short prefix so it can still be recognised.

    Reports end up in terminals, CI logs and code-scanning dashboards. A tool
    that prints the secret it found has just leaked it a second time.
    """
    return secret[:_VISIBLE_PREFIX] + _MASK


def redact_spans(content: str, spans: list[tuple[int, int]]) -> str:
    """Return ``content`` with every ``(start, end)`` span redacted."""
    result = content
    for start, end in sorted(spans, reverse=True):
        result = result[:start] + redact(result[start:end]) + result[end:]
    return result


def shannon_entropy(text: str) -> float:
    """Shannon entropy of ``text`` in bits per character.

    It measures how evenly the characters are spread: ``aaaa`` scores 0,
    English prose around 4, and random base64 approaches 6. A string cannot
    score above ``log2(len(text))``, so short strings are never high-entropy.
    """
    if not text:
        return 0.0
    length = len(text)
    return -sum((count / length) * math.log2(count / length) for count in Counter(text).values())


def is_placeholder(value: str) -> bool:
    """True if ``value`` stands in for a secret instead of being one.

    This is the main defence against false positives: documentation, sample
    configuration and tests are full of strings that have the shape of a
    credential but were typed by a person, not generated.
    """
    lowered = value.lower()
    if lowered in _COMMON_DEV_VALUES:
        return True
    if _is_reference(value):
        return True
    if any(word in lowered for word in _PLACEHOLDER_WORDS):
        return True
    if _REPEATED_CHARACTER.search(value) or _has_sequence(lowered):
        return True
    return len(value) >= _MIN_LENGTH_FOR_ENTROPY and shannon_entropy(value) < _MIN_SECRET_ENTROPY


def _is_reference(value: str) -> bool:
    """True for template and variable syntax: ``${VAR}``, ``<key>``, ``{name}``, ``%VAR%``."""
    if any(marker in value for marker in _TEMPLATE_MARKERS) or _BATCH_VARIABLE.search(value):
        return True
    if value.startswith("$"):
        return True
    return (value.startswith("<") and value.endswith(">")) or (
        value.startswith("{") and value.endswith("}")
    )


def _has_sequence(text: str) -> bool:
    """True if ``text`` holds a keyboard-walk run such as ``123456`` or ``fedcba``."""
    ascending = descending = 1
    for previous, current in pairwise(text):
        step = ord(current) - ord(previous)
        ascending = ascending + 1 if step == 1 else 1
        descending = descending + 1 if step == -1 else 1
        if max(ascending, descending) >= _SEQUENCE_LENGTH:
            return True
    return False
