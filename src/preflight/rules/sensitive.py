"""Redaction of everything sensitive on a line, for the snippet of a finding.

A finding prints the line it is about. A secret or a piece of personal
data elsewhere on that line would be printed with it, in a terminal, a CI
log or a SARIF upload, unless every snippet masks everything the rules can
recognise, not only what its own rule matched.
"""

from __future__ import annotations

from preflight.rules.secrets.values import redact_spans

Span = tuple[int, int]


def sensitive_spans(path: str, content: str) -> list[Span]:
    """The spans of every secret and piece of personal data on the line, merged."""
    # The rules import this module, so their finders are imported here,
    # when the first snippet is built, to keep the imports acyclic.
    from preflight.rules.personal import find_emails, find_ibans, find_phone_numbers
    from preflight.rules.secrets.entropy import find_random_values
    from preflight.rules.secrets.generic import find_named_secrets
    from preflight.rules.secrets.tokens import find_known_tokens

    spans = [(token.start, token.end) for token in find_known_tokens(content) if token.sensitive]
    spans += [(item.start, item.end) for item in find_named_secrets(path, content)]
    spans += find_random_values(path, content)
    spans += find_emails(content, path) + find_phone_numbers(content) + find_ibans(content)
    return _merge(spans)


def redact_line(path: str, content: str) -> str:
    """``content`` with every secret and piece of personal data masked."""
    return redact_spans(content, sensitive_spans(path, content))


def _merge(spans: list[Span]) -> list[Span]:
    merged: list[Span] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged
