"""Classifies repository paths: tests, lockfiles and source code.

Several rules need the same answers ("is this a test?", "is this a
lockfile?"), so the heuristics live here instead of being repeated.
"""

from __future__ import annotations

import re
from enum import StrEnum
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


class Category(StrEnum):
    """What role a file plays in a project. Declaration order is report order."""

    SOURCE = "Source"
    TESTS = "Tests"
    DOCS = "Documentation"
    DEPENDENCIES = "Dependencies and build"
    CI = "CI/CD"
    CONFIG = "Configuration"
    ASSETS = "Assets"
    OTHER = "Other"


_CI_PREFIXES = (".github/", ".circleci/", ".gitlab/", ".buildkite/")
_CI_NAMES = frozenset(
    {
        ".gitlab-ci.yml",
        "Jenkinsfile",
        "azure-pipelines.yml",
        ".travis.yml",
        "bitbucket-pipelines.yml",
    }
)
_MANIFEST_NAMES = frozenset(
    {
        "pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "environment.yml",
        "package.json", "go.mod", "Cargo.toml", "Gemfile", "pom.xml", "build.gradle",
        "build.gradle.kts", "composer.json", "pubspec.yaml", "mix.exs",
    }
)  # fmt: skip
_DOC_EXTENSIONS = frozenset({".md", ".mdx", ".rst", ".adoc", ".txt"})
_DOC_NAMES = frozenset({"LICENSE", "NOTICE", "AUTHORS", "CHANGELOG", "README", "CODEOWNERS"})
_CONFIG_EXTENSIONS = frozenset(
    {".toml", ".yaml", ".yml", ".json", ".ini", ".cfg", ".conf", ".properties", ".tf", ".xml"}
)
_CONFIG_NAMES = frozenset({"Dockerfile", "Makefile", "Procfile", "Vagrantfile"})
_ASSET_EXTENSIONS = frozenset(
    {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".svg", ".avif",
        ".woff", ".woff2", ".ttf", ".otf", ".eot", ".pdf", ".mp3", ".mp4", ".wav",
    }
)  # fmt: skip
_EXTRA_SOURCE_EXTENSIONS = frozenset(
    {".sh", ".bash", ".zsh", ".ps1", ".sql", ".html", ".css", ".scss", ".vue", ".svelte", ".h"}
)


def categorize(path: str) -> Category:
    """Assign a path to exactly one category. The first matching test wins."""
    parsed = PurePosixPath(path)
    name, extension = parsed.name, parsed.suffix.lower()
    if is_test_path(path):
        return Category.TESTS
    if path.startswith(_CI_PREFIXES) or name in _CI_NAMES:
        return Category.CI
    if is_lockfile(path) or name in _MANIFEST_NAMES or name.startswith("requirements"):
        return Category.DEPENDENCIES
    if extension in _DOC_EXTENSIONS or name in _DOC_NAMES or parsed.parts[0] == "docs":
        return Category.DOCS
    if is_source_file(path) or extension in _EXTRA_SOURCE_EXTENSIONS:
        return Category.SOURCE
    if extension in _ASSET_EXTENSIONS:
        return Category.ASSETS
    if extension in _CONFIG_EXTENSIONS or name in _CONFIG_NAMES or name.startswith("."):
        return Category.CONFIG
    return Category.OTHER


def is_migration(path: str) -> bool:
    """True for database migration scripts, which deserve a second look."""
    parts = [part.lower() for part in PurePosixPath(path).parts[:-1]]
    return any(part in ("migrations", "migrate", "alembic") for part in parts)
