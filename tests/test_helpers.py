"""Tests for the shared test helpers."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from tests.conftest import COLOUR_VARIABLES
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


def test_colour_settings_are_cleared_for_every_test() -> None:
    assert not set(COLOUR_VARIABLES) & set(os.environ)


def test_child_processes_inherit_the_cleared_settings() -> None:
    script = f"import os, sys; sys.exit(any(n in os.environ for n in {COLOUR_VARIABLES!r}))"
    assert subprocess.run([sys.executable, "-c", script], check=False).returncode == 0
