"""Helpers that reason about a candidate secret value."""

from __future__ import annotations

_VISIBLE_PREFIX = 4
_MASK = "****"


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
