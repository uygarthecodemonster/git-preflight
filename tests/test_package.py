"""Smoke test for the installed package."""

import re

import preflight


def test_version_is_a_semantic_version() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", preflight.__version__)
