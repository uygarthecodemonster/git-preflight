"""Tests for inline suppression comments."""

from __future__ import annotations

import pytest

from preflight.suppress import is_suppressed


@pytest.mark.parametrize(
    "content",
    [
        "token = load()  # preflight: ignore[PF001]",
        "token = load()  # preflight: ignore[PF004, PF001]",
        "token = load()  # preflight:ignore[PF001]",
        "token = load()  # preflight:   ignore[ PF001 ]",
        "token = load()  # preflight: ignore[pf001]",
        "const token = load(); // preflight: ignore[PF001]",
        "SELECT 1; -- preflight: ignore[PF001]",
        "value /* preflight: ignore[PF001] */",
        "token = load()  # noqa: E501  preflight: ignore[PF001]",
        "token = load()  # preflight: ignore",
        "token = load()  # preflight: ignore -- rotated key, see ticket",
    ],
)
def test_suppressed(content: str) -> None:
    assert is_suppressed(content, "PF001")


@pytest.mark.parametrize(
    "content",
    [
        "token = load()",
        "token = load()  # preflight: ignore[PF004]",
        "token = load()  # preflight: ignore[]",
        "token = load()  # preflight: ignore[PF0010]",
        "token = load()  # preflight ignore[PF001]",
        "token = load()  # ignore[PF001]",
        "token = load()  # type: ignore[PF001]",
        "",
    ],
)
def test_not_suppressed(content: str) -> None:
    assert not is_suppressed(content, "PF001")
