"""Tests for the secret value helpers."""

from __future__ import annotations

from preflight.rules.secrets.values import redact, redact_spans


def test_redact_keeps_a_short_prefix() -> None:
    assert redact("abcdefghijklmnop") == "abcd****"


def test_redact_never_reveals_more_than_the_prefix() -> None:
    assert redact("abc") == "abc****"
    assert redact("") == "****"


def test_redact_spans_replaces_each_span() -> None:
    content = "a=SECRETONE b=SECRETTWO end"
    assert redact_spans(content, [(2, 11), (14, 23)]) == "a=SECR**** b=SECR**** end"


def test_redact_spans_accepts_spans_in_any_order() -> None:
    content = "a=SECRETONE b=SECRETTWO end"
    assert redact_spans(content, [(14, 23), (2, 11)]) == "a=SECR**** b=SECR**** end"


def test_redact_spans_without_spans_is_the_identity() -> None:
    assert redact_spans("nothing here", []) == "nothing here"
