"""Tests for the secret value helpers."""

from __future__ import annotations

import pytest

from preflight.rules.secrets.values import is_placeholder, redact, redact_spans, shannon_entropy
from tests import tokens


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


class TestShannonEntropy:
    def test_empty_string_has_no_entropy(self) -> None:
        assert shannon_entropy("") == 0.0

    def test_single_repeated_character_has_no_entropy(self) -> None:
        assert shannon_entropy("aaaaaaaa") == 0.0

    def test_two_equally_likely_characters_carry_one_bit(self) -> None:
        assert shannon_entropy("abababab") == pytest.approx(1.0)

    def test_all_distinct_characters_reach_the_length_bound(self) -> None:
        assert shannon_entropy("abcdefgh") == pytest.approx(3.0)
        assert shannon_entropy("0123456789abcdef") == pytest.approx(4.0)

    def test_order_does_not_matter(self) -> None:
        assert shannon_entropy("aabbccdd") == pytest.approx(shannon_entropy("abcdabcd"))

    def test_random_tokens_score_higher_than_prose_and_placeholders(self) -> None:
        random_base62 = tokens.pseudo_random(40)
        random_hex = tokens.pseudo_random(40, "0123456789abcdef")
        assert shannon_entropy(random_base62) > 4.5
        assert 3.5 < shannon_entropy(random_hex) <= 4.0
        assert shannon_entropy("the quick brown fox jumps over the lazy dog") < 4.5
        assert shannon_entropy("xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx") == 0.0


class TestIsPlaceholder:
    @pytest.mark.parametrize(
        "value",
        [
            "AKIAIOSFODNN7EXAMPLE",
            "your-api-key-here",
            "YOUR_SECRET_KEY",
            "<your-key>",
            "<API_TOKEN>",
            "changeme",
            "CHANGE_ME_IN_PRODUCTION",
            "replace-with-real-token",
            "dummy-token-for-docs",
            "fake_key_abc",
            "sample-value-9f3k2",
            "REDACTED",
            "xxxxxxxxxxxxxxxxxxxx",
            "ghp_" + "X" * 36,
            "sk_live_************************",
            "${API_KEY}",
            "$API_KEY",
            "%DB_PASSWORD%",
            "%RANDOM%@%RANDOM%",
            "%CD%\\config",
            "%AB%",
            "{{ secrets.token }}",
            "{api_key}",
            "%(password)s",
            "#{ENV['TOKEN']}",
            "<%= token %>",
            "password",
            "Postgres",
            "aaaaaaaaaaaaaaaaaaaaaaaa",
            "abcabcabcabcabcabcabc",
            "deadbeefdeadbeefdeadbeefdeadbeef",
            "1234567890",
            "sk_live_" + "abcdefghijklmnopqrstuvwx",
            "0123456789abcdef0123456789abcdef",
            "zyxwvutsrqponm",
            "000000000000",
        ],
    )
    def test_placeholders(self, value: str) -> None:
        assert is_placeholder(value)

    @pytest.mark.parametrize(
        "value",
        [
            tokens.aws_access_key_id(),
            tokens.github_token(),
            tokens.stripe_key(mode="test"),
            tokens.slack_token(),
            tokens.json_web_token(),
            tokens.pseudo_random(32, "0123456789abcdef"),
            tokens.pseudo_random(12),
            "hunter2!",
            "Tr0ub4dor&3",
            "Zx81kq%C3%B1mvB7",
            "Zx81%E2%82%ACkq02",
            "Zx81kq02%C3%A4%",
            "correct-horse-battery",
        ],
    )
    def test_real_looking_values(self, value: str) -> None:
        assert not is_placeholder(value)
