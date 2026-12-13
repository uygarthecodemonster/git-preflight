"""Tests for the shared test helpers."""

from __future__ import annotations

import pytest

from tests.helpers import plain_text

ESC = "\x1b"


@pytest.mark.parametrize(
    ("styled", "expected"),
    [
        (f"{ESC}[1mUsage:{ESC}[0m preflight", "Usage: preflight"),
        (
            f"{ESC}[1;33mUsage: {ESC}[0m{ESC}[1mpreflight{ESC}[0m [OPTIONS]",
            "Usage: preflight [OPTIONS]",
        ),
        (f"{ESC}[38;5;208mwarn{ESC}[0m", "warn"),
        (f"{ESC}[38;2;255;0;0mred{ESC}[39m", "red"),
        (f"{ESC}[2K{ESC}[1Aprogress", "progress"),
        (f"{ESC}]8;;https://example.com{ESC}\\link{ESC}]8;;{ESC}\\", "link"),
        (f"{ESC}]0;title\x07text", "text"),
    ],
)
def test_terminal_styling_is_removed(styled: str, expected: str) -> None:
    assert plain_text(styled) == expected


@pytest.mark.parametrize(
    "text",
    ["", "Usage: preflight [OPTIONS] COMMAND [ARGS]...", "a [1m b", "line one\nline two\n"],
)
def test_plain_text_is_left_alone(text: str) -> None:
    assert plain_text(text) == text
