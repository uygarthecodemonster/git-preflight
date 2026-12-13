"""PF003: random-looking string literals with no other identifying context."""

from __future__ import annotations

import re
from collections.abc import Iterator
from itertools import pairwise

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.paths import is_lockfile
from preflight.rules.base import LineRule
from preflight.rules.lexing import string_quotes
from preflight.rules.secrets.generic import (
    allows_bare_values,
    find_assignments,
    find_auth_headers,
    find_query_parameters,
)
from preflight.rules.secrets.tokens import find_known_tokens
from preflight.rules.secrets.values import is_placeholder, shannon_entropy
from preflight.rules.sensitive import redact_line

# Shorter strings cannot reach a meaningful entropy, and longer ones are
# encoded data (images, certificates) far more often than credentials.
_MIN_LENGTH = 32
_MAX_LENGTH = 100
_MIN_ENTROPY = 4.3
_MIN_CLASS_CHANGES = 0.45

_BODY = rf"[A-Za-z0-9+/_-]{{{_MIN_LENGTH},{_MAX_LENGTH}}}={{0,2}}"
_QUOTED = re.compile(rf"(?P<quote>[\"'`])(?P<value>{_BODY})(?P=quote)")
_BARE = re.compile(rf"[:=]\s*(?P<value>{_BODY})\s*$")
_HEX = re.compile(r"(?:0x)?[0-9a-fA-F]+")

# Words on the line that explain a random-looking string as something other
# than a credential: a digest, an identifier or encoded data.
_BENIGN_CONTEXT = re.compile(
    r"integrity|checksum|digest|sha\d|md5|hash|fingerprint|etag|nonce|commit|revision"
    r"|uuid|guid|base64|b64|data:|image|icon|font|certificate|public",
    re.IGNORECASE,
)
_GENERATED_SUFFIXES = (
    ".min.js", ".min.css", ".map", ".svg", ".ipynb", ".snap", ".pem", ".crt", ".cer", ".pub",
)  # fmt: skip


def find_random_values(path: str, content: str) -> list[tuple[int, int]]:
    """Spans of the random-looking values on a line that no other secret rule names."""
    if _BENIGN_CONTEXT.search(content):
        return []
    bare_values = allows_bare_values(path)
    matches = list(_QUOTED.finditer(content))
    if bare_values:
        matches += list(_BARE.finditer(content))
    # Spans the more specific secret rules already report.
    claimed = [(token.start, token.end) for token in find_known_tokens(content)]
    claimed += [
        (item.start, item.end)
        for item in (
            *find_assignments(content, bare_values=bare_values, quotes=string_quotes(path)),
            *find_auth_headers(content),
            *find_query_parameters(content),
        )
    ]
    found: list[tuple[int, int]] = []
    for match in matches:
        start, end = match.span("value")
        if any(start < other_end and end > other_start for other_start, other_end in claimed):
            continue
        value = match.group("value")
        if is_placeholder(value) or not looks_random(value):
            continue
        claimed.append((start, end))
        found.append((start, end))
    return found


def looks_random(value: str) -> bool:
    """True if ``value`` reads like generated key material.

    Entropy alone does not separate a random string from a long identifier:
    ``getUserProfileSettingsFromDatabaseV2`` scores about 4.1 bits per
    character, a random 32-character token about 4.5. What differs is how
    often neighbouring characters change class (lower, upper, digit, symbol).
    Random text changes about 60% of the time, camelCase and snake_case names
    about 35%. Requiring both signals is what keeps this rule quiet.
    """
    body = value.rstrip("=")
    if _HEX.fullmatch(body):
        # A bare hex string is a digest, a commit or an ID far more often
        # than a secret. Hex credentials are caught by name through PF002.
        return False
    classes = [_character_class(char) for char in body]
    if not {"lower", "upper", "digit"} <= set(classes):
        return False
    changes = sum(left != right for left, right in pairwise(classes)) / (len(classes) - 1)
    return changes >= _MIN_CLASS_CHANGES and shannon_entropy(body) >= _MIN_ENTROPY


def _character_class(char: str) -> str:
    if char.islower():
        return "lower"
    if char.isupper():
        return "upper"
    return "digit" if char.isdigit() else "symbol"


class HighEntropyRule(LineRule):
    """Warns about random-looking literals that no other secret rule names."""

    id = "PF003"
    name = "secret-entropy"
    description = "An added line contains a random-looking string that may be a secret."
    default_severity = Severity.WARNING
    fix = "If this is a credential, remove and rotate it; otherwise add an ignore comment."
    skips_test_files = True

    def applies_to(self, file: DiffFile) -> bool:
        path = file.path.lower()
        if path.endswith(_GENERATED_SUFFIXES):
            return False
        return not is_lockfile(file.path)

    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        found = find_random_values(file.path, line.content)
        if not found:
            return
        snippet = redact_line(file.path, line.content)
        for _ in found:
            yield self.finding(
                file, "High-entropy string, possibly a secret", line=line, snippet=snippet
            )
