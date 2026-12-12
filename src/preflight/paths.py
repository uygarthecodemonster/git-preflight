"""Classifies repository paths: tests, lockfiles and source code.

Several rules need the same answers ("is this a test?", "is this a
lockfile?"), so the heuristics live here instead of being repeated.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

_TEST_DIRECTORIES = frozenset(
    {
        "test", "tests", "testing", "__tests__", "spec", "specs", "e2e",
        "testdata", "fixtures", "__fixtures__", "mocks", "__mocks__",
    }
)  # fmt: skip
_TEST_FILE_NAME = re.compile(
    r"""
      ^test_.*\.py$                               # test_login.py
    | ^conftest\.py$
    | _test\.(?:py|go|rb|rs|c|cc|cpp|dart|exs)$   # login_test.go
    | \.(?:test|spec)\.[cm]?[jt]sx?$              # login.test.ts
    | _spec\.rb$                                  # login_spec.rb
    | (?:Test|Tests|IT|Spec)\.(?:java|kt|cs|scala|swift|groovy|php)$
    """,
    re.VERBOSE,
)

_LOCKFILE_NAMES = frozenset(
    {
        "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
        "bun.lock", "poetry.lock", "Pipfile.lock", "uv.lock", "pdm.lock",
        "Cargo.lock", "Gemfile.lock", "composer.lock", "go.sum", "flake.lock",
        "packages.lock.json", "mix.lock", "pubspec.lock", "Podfile.lock",
        "gradle.lockfile", "Package.resolved",
    }
)  # fmt: skip

SOURCE_EXTENSIONS = frozenset(
    {
        ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rb", ".rs",
        ".java", ".kt", ".scala", ".cs", ".php", ".swift", ".dart", ".c", ".cc",
        ".cpp", ".ex", ".exs",
    }
)  # fmt: skip


def is_test_path(path: str) -> bool:
    """True for test files and for anything under a test or fixture directory."""
    parsed = PurePosixPath(path)
    if any(part.lower() in _TEST_DIRECTORIES for part in parsed.parts[:-1]):
        return True
    return _TEST_FILE_NAME.search(parsed.name) is not None


def is_lockfile(path: str) -> bool:
    """True for dependency lockfiles, which are generated and full of hashes."""
    name = PurePosixPath(path).name
    return name in _LOCKFILE_NAMES or name.endswith(".lock")


def is_source_file(path: str) -> bool:
    """True for files in a programming language that is normally unit tested."""
    return PurePosixPath(path).suffix.lower() in SOURCE_EXTENSIONS
