"""PF001: credentials in a format that identifies their provider."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.rules.base import LineRule
from preflight.rules.secrets.values import redact_spans

_SECRET_GROUP = "secret"


@dataclass(frozen=True)
class TokenPattern:
    """A credential format. The ``secret`` group marks the sensitive part."""

    name: str
    regex: re.Pattern[str]

    def find(self, content: str) -> Iterator[tuple[int, int]]:
        """Yield the ``(start, end)`` span of every secret in ``content``."""
        for match in self.regex.finditer(content):
            yield match.span(_SECRET_GROUP)


def _pattern(name: str, regex: str) -> TokenPattern:
    return TokenPattern(name=name, regex=re.compile(regex))


TOKEN_PATTERNS: tuple[TokenPattern, ...] = (
    # Access key IDs are 20 characters: a 4-character type prefix followed by
    # 16 characters of base32.
    _pattern(
        "AWS access key ID",
        r"\b(?P<secret>(?:AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16})\b",
    ),
    # ghp_ personal, gho_ OAuth, ghu_ user-to-server, ghs_ server-to-server
    # and ghr_ refresh tokens share one shape.
    _pattern("GitHub token", r"\b(?P<secret>gh[pousr]_[A-Za-z0-9]{36,255})\b"),
    _pattern(
        "GitHub fine-grained token",
        r"\b(?P<secret>github_pat_[A-Za-z0-9]{22}_[A-Za-z0-9]{59})\b",
    ),
    # sk_ secret and rk_ restricted keys. Test-mode keys are reported too:
    # they still grant API access to the account's test data.
    _pattern("Stripe API key", r"\b(?P<secret>[sr]k_(?:live|test)_[A-Za-z0-9]{24,99})\b"),
    _pattern("Stripe webhook secret", r"\b(?P<secret>whsec_[A-Za-z0-9]{32,})\b"),
)


def find_known_tokens(content: str) -> list[tuple[int, int, str]]:
    """Return ``(start, end, pattern name)`` for each token, without overlaps."""
    found: list[tuple[int, int, str]] = []
    for pattern in TOKEN_PATTERNS:
        for start, end in pattern.find(content):
            if all(end <= other_start or start >= other_end for other_start, other_end, _ in found):
                found.append((start, end, pattern.name))
    return sorted(found)


class KnownTokenRule(LineRule):
    """Blocks credentials whose format identifies the provider."""

    id = "PF001"
    name = "secret-token"
    description = "An added line contains a credential in a known provider format."
    default_severity = Severity.ERROR
    fix = "Remove the secret, rotate it, and load it from the environment or a secret manager."

    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        tokens = find_known_tokens(line.content)
        if not tokens:
            return
        snippet = redact_spans(line.content, [(start, end) for start, end, _ in tokens])
        for _, _, name in tokens:
            yield self.finding(file, f"{name} detected", line=line, snippet=snippet)
