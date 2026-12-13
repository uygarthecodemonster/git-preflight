"""Tests for the string literal check shared by line rules."""

from __future__ import annotations

import pytest

from preflight.rules.lexing import in_string, string_opener, string_quotes


@pytest.mark.parametrize(
    ("path", "quotes"),
    [
        ("app.py", "\"'"),
        ("lib/tool.rb", "\"'"),
        ("config.yaml", "\"'"),
        ("web/app.js", "\"'`"),
        ("web/App.TSX", "\"'`"),
        ("main.go", '"`'),
        ("main.rs", '"'),
        ("Main.java", '"'),
        ("Program.cs", '"'),
        ("README.md", ""),
        ("notes.txt", ""),
        ("LICENSE", ""),
    ],
)
def test_quote_characters_by_file_type(path: str, quotes: str) -> None:
    assert string_quotes(path) == quotes


@pytest.mark.parametrize(
    ("text", "needle", "expected"),
    [
        ('x = "call()"', "call", True),
        ("x = 'call()'", "call", True),
        ('x = "a"; call()', "call", False),
        ('x = "it\'s"; call()', "call", False),
        ('x = "say \\"hi\\" call()"', "call", True),
        ('x = "C:\\\\"; call()', "call", False),
        ('x = ["a", "call()"]', "call", True),
        ("call()", "call", False),
        ('"""call()"""', "call", True),
    ],
)
def test_position_inside_a_string(text: str, needle: str, expected: bool) -> None:
    assert in_string(text, text.index(needle), "\"'") is expected


def test_only_the_given_quotes_open_a_string() -> None:
    text = "fn show<'a>(value: &'a str) { call() }"
    assert not in_string(text, text.index("call"), '"')
    assert in_string("it's a call()", 7, "\"'")
    assert not in_string("it's a call()", 7, "")


def test_backtick_strings() -> None:
    text = "const hint = `use call() here`;"
    assert in_string(text, text.index("call"), "\"'`")
    assert not in_string(text, text.index("call"), "\"'")


def test_position_at_the_opening_quote_is_outside() -> None:
    text = 'x = "call()"'
    assert not in_string(text, text.index('"'), "\"'")


def test_string_opener_names_the_quote() -> None:
    text = """say("it's") + 'a "b" c'"""
    assert string_opener(text, text.index("it"), "\"'") == '"'
    assert string_opener(text, text.index(" + "), "\"'") == ""
    assert string_opener(text, text.index("b"), "\"'") == "'"
    assert string_opener(text, text.index("b"), "") == ""
