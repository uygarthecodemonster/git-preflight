"""PF001: credentials in a format that identifies their provider."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.rules.base import LineRule
from preflight.rules.secrets.values import is_placeholder, redact_spans

_SECRET_GROUP = "secret"


@dataclass(frozen=True)
class TokenPattern:
    """A credential format. The ``secret`` group marks the sensitive part.

    ``sensitive`` is False when the match only announces a secret, as a
    private key header does, and can be shown as it is.
    """

    name: str
    regex: re.Pattern[str]
    sensitive: bool = True

    def find(self, content: str) -> Iterator[tuple[int, int]]:
        """Yield the ``(start, end)`` span of every secret in ``content``."""
        for match in self.regex.finditer(content):
            yield match.span(_SECRET_GROUP)


def _pattern(name: str, regex: str, *, sensitive: bool = True) -> TokenPattern:
    return TokenPattern(name=name, regex=re.compile(regex), sensitive=sensitive)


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
    # xoxb- bot, xoxp- user, xoxa-/xoxr- app and refresh tokens: numeric team
    # and user IDs followed by a random part.
    _pattern("Slack token", r"\b(?P<secret>xox[abeoprs]-(?:\d+-)+[A-Za-z0-9]{20,})\b"),
    _pattern(
        "Slack webhook URL",
        r"(?P<secret>https://hooks\.slack\.com/services/"
        r"T[A-Z0-9]{8,}/B[A-Z0-9]{8,}/[A-Za-z0-9]{20,})",
    ),
    _pattern("GitLab token", r"\b(?P<secret>glpat-[A-Za-z0-9_-]{20,})(?![A-Za-z0-9_-])"),
    _pattern("npm access token", r"\b(?P<secret>npm_[A-Za-z0-9]{36})\b"),
    # Every PyPI token starts with the base64 of its "pypi.org" macaroon
    # location, which makes the prefix far more specific than "pypi-".
    _pattern(
        "PyPI API token",
        r"\b(?P<secret>pypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{50,})(?![A-Za-z0-9_-])",
    ),
    _pattern("Google API key", r"\b(?P<secret>AIza[A-Za-z0-9_-]{35})(?![A-Za-z0-9_-])"),
    _pattern(
        "SendGrid API key",
        r"\b(?P<secret>SG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43})(?![A-Za-z0-9_-])",
    ),
    _pattern("Twilio API key", r"\b(?P<secret>SK[0-9a-f]{32})\b"),
    # OpenAI keys embed the marker "T3BlbkFJ" (base64 of "OpenAI"), which
    # separates them from the many other products that use an "sk-" prefix.
    _pattern(
        "OpenAI API key",
        r"\b(?P<secret>sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}T3BlbkFJ[A-Za-z0-9_-]{20,})"
        r"(?![A-Za-z0-9_-])",
    ),
    _pattern(
        "Anthropic API key",
        r"\b(?P<secret>sk-ant-[a-z]+\d{2}-[A-Za-z0-9_-]{80,})(?![A-Za-z0-9_-])",
    ),
    _pattern("Hugging Face token", r"\b(?P<secret>hf_[A-Za-z]{34})\b"),
    # Header and payload are base64url JSON objects, so both start with
    # "eyJ" (the encoding of '{"').
    _pattern(
        "JSON Web Token",
        r"\b(?P<secret>eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{16,})"
        r"(?![A-Za-z0-9_-])",
    ),
    # PEM and OpenSSH private keys, and armoured PGP private key blocks. The
    # key material is on the following lines, so the header is enough.
    _pattern(
        "Private key",
        r"(?P<secret>-----BEGIN (?:(?:RSA|EC|DSA|OPENSSH|ENCRYPTED|PGP) )?"
        r"PRIVATE KEY(?: BLOCK)?-----)",
        sensitive=False,
    ),
    # scheme://user:password@host. Listed last so a provider token used as
    # the password is reported under its own, more specific name. A password
    # equal to the user name ("postgres:postgres") is a local default.
    _pattern(
        "Password in URL",
        r"\b[A-Za-z][A-Za-z0-9+.-]*://(?P<user>[^\s:/@'\"]*):(?!(?P=user)@)"
        r"(?P<secret>[^\s:/@'\"]{3,})@[A-Za-z0-9\[]",
    ),
)


@dataclass(frozen=True)
class TokenMatch:
    """Where a known token sits on a line."""

    start: int
    end: int
    name: str
    sensitive: bool


def find_known_tokens(content: str) -> list[TokenMatch]:
    """Return every token on the line, left to right and without overlaps.

    Values that are obviously placeholders, such as the key ID from the AWS
    documentation, are left out.
    """
    found: list[TokenMatch] = []
    for pattern in TOKEN_PATTERNS:
        for start, end in pattern.find(content):
            if pattern.sensitive and is_placeholder(content[start:end]):
                continue
            if all(end <= other.start or start >= other.end for other in found):
                found.append(TokenMatch(start, end, pattern.name, pattern.sensitive))
    return sorted(found, key=lambda match: match.start)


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
        spans = [(token.start, token.end) for token in tokens if token.sensitive]
        snippet = redact_spans(line.content, spans)
        for token in tokens:
            yield self.finding(file, f"{token.name} detected", line=line, snippet=snippet)
