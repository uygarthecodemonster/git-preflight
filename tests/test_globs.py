"""Tests for gitignore-style glob matching."""

from __future__ import annotations

import pytest

from preflight.globs import GlobSet


@pytest.mark.parametrize(
    ("pattern", "path"),
    [
        ("*.min.js", "app.min.js"),
        ("*.min.js", "static/js/app.min.js"),
        ("node_modules", "node_modules/left-pad/index.js"),
        ("node_modules", "web/node_modules/left-pad/index.js"),
        ("docs/", "docs/guide.md"),
        ("docs/", "src/docs/guide.md"),
        ("docs/**", "docs/guide.md"),
        ("docs/**", "docs/api/v1/index.md"),
        ("/build", "build/lib/a.o"),
        ("**/fixtures/**", "fixtures/a.json"),
        ("**/fixtures/**", "tests/unit/fixtures/a.json"),
        ("src/**/test_*.py", "src/test_a.py"),
        ("src/**/test_*.py", "src/pkg/sub/test_a.py"),
        ("src/*.py", "src/a.py"),
        ("file?.txt", "file1.txt"),
        ("[abc].py", "b.py"),
        ("[a-c].py", "c.py"),
        ("[!a].py", "b.py"),
        ("[^a].py", "b.py"),
        ("a[.py", "a[.py"),
        ("dist/**/*.map", "dist/js/app.js.map"),
        ("package-lock.json", "frontend/package-lock.json"),
        ("my docs/*.md", "my docs/read me.md"),
        ("café/*", "café/menü.md"),
        ("a+b (1).txt", "a+b (1).txt"),
    ],
)
def test_matches(pattern: str, path: str) -> None:
    assert GlobSet([pattern]).matches(path)


@pytest.mark.parametrize(
    ("pattern", "path"),
    [
        ("*.min.js", "app.js"),
        ("*.js", "app.jsx"),
        ("node_modules", "my_node_modules/a.js"),
        ("docs/**", "src/docs/guide.md"),
        ("docs/**", "docs"),
        ("/build", "src/build/a.o"),
        ("src/*.py", "src/pkg/a.py"),
        ("src/*.py", "lib/src/a.py"),
        ("file?.txt", "file12.txt"),
        ("file?.txt", "file/.txt"),
        ("[abc].py", "d.py"),
        ("[!a].py", "a.py"),
        ("a.b", "aXb"),
        ("*.PY", "a.py"),
    ],
)
def test_does_not_match(pattern: str, path: str) -> None:
    assert not GlobSet([pattern]).matches(path)


def test_any_pattern_may_match() -> None:
    globs = GlobSet(["*.lock", "vendor/"])
    assert globs.matches("poetry.lock")
    assert globs.matches("vendor/lib.py")
    assert not globs.matches("src/app.py")


def test_empty_set_matches_nothing_and_is_falsy() -> None:
    globs = GlobSet([])
    assert not globs
    assert not globs.matches("anything")
    assert GlobSet(["*"])
