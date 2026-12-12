"""Tests for path classification."""

from __future__ import annotations

import pytest

from preflight.paths import (
    Category,
    categorize,
    is_lockfile,
    is_migration,
    is_source_file,
    is_test_path,
)


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_login.py",
        "tests/unit/helpers.py",
        "test_login.py",
        "pkg/conftest.py",
        "pkg/login_test.py",
        "auth/login_test.go",
        "src/login.test.ts",
        "src/Login.spec.tsx",
        "src/login.test.mjs",
        "src/__tests__/login.js",
        "spec/models/user_spec.rb",
        "src/test/java/LoginTest.java",
        "app/LoginTests.cs",
        "app/LoginIT.java",
        "internal/parser/testdata/input.json",
        "tests/fixtures/secrets.env",
        "web/__mocks__/api.js",
        "e2e/login.cy.ts",
        "Tests/LoginTests.swift",
    ],
)
def test_is_test_path(path: str) -> None:
    assert is_test_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "src/auth/login.py",
        "src/testing.py",
        "src/contest.py",
        "src/latest.go",
        "src/attest.ts",
        "protest/app.py",
        "src/Contest.java",
        "tests.py",
        "README.md",
    ],
)
def test_is_not_test_path(path: str) -> None:
    assert not is_test_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "package-lock.json",
        "frontend/yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "Pipfile.lock",
        "uv.lock",
        "Cargo.lock",
        "go.sum",
        "ios/Podfile.lock",
        "custom-tool.lock",
        "packages.lock.json",
    ],
)
def test_is_lockfile(path: str) -> None:
    assert is_lockfile(path)


@pytest.mark.parametrize(
    "path", ["package.json", "go.mod", "lock.py", "locks/readme.md", "x.locked"]
)
def test_is_not_lockfile(path: str) -> None:
    assert not is_lockfile(path)


@pytest.mark.parametrize("path", ["a.py", "src/App.TSX", "cmd/main.go", "lib/a.rb", "A.java"])
def test_is_source_file(path: str) -> None:
    assert is_source_file(path)


@pytest.mark.parametrize("path", ["README.md", "config.yaml", "Makefile", "data.json", "a.pyc"])
def test_is_not_source_file(path: str) -> None:
    assert not is_source_file(path)


@pytest.mark.parametrize(
    ("path", "category"),
    [
        ("src/auth/login.py", Category.SOURCE),
        ("web/src/App.tsx", Category.SOURCE),
        ("scripts/release.sh", Category.SOURCE),
        ("db/schema.sql", Category.SOURCE),
        ("web/styles/main.css", Category.SOURCE),
        ("tests/test_login.py", Category.TESTS),
        ("src/auth/login_test.go", Category.TESTS),
        ("tests/fixtures/users.json", Category.TESTS),
        ("README.md", Category.DOCS),
        ("docs/guide/install.rst", Category.DOCS),
        ("docs/conf.py", Category.DOCS),
        ("LICENSE", Category.DOCS),
        ("pyproject.toml", Category.DEPENDENCIES),
        ("requirements-dev.txt", Category.DEPENDENCIES),
        ("frontend/package.json", Category.DEPENDENCIES),
        ("frontend/package-lock.json", Category.DEPENDENCIES),
        ("go.sum", Category.DEPENDENCIES),
        (".github/workflows/ci.yml", Category.CI),
        (".github/dependabot.yml", Category.CI),
        (".gitlab-ci.yml", Category.CI),
        ("Jenkinsfile", Category.CI),
        ("config/settings.yaml", Category.CONFIG),
        ("Dockerfile", Category.CONFIG),
        (".gitignore", Category.CONFIG),
        (".env.example", Category.CONFIG),
        ("infra/main.tf", Category.CONFIG),
        ("assets/logo.png", Category.ASSETS),
        ("static/fonts/inter.woff2", Category.ASSETS),
        ("docs/diagram.svg", Category.DOCS),
        ("data/export.csv", Category.OTHER),
        ("bin/tool", Category.OTHER),
    ],
)
def test_categorize(path: str, category: Category) -> None:
    assert categorize(path) is category


def test_categories_are_declared_in_report_order() -> None:
    assert [category.value for category in Category] == [
        "Source",
        "Tests",
        "Documentation",
        "Dependencies and build",
        "CI/CD",
        "Configuration",
        "Assets",
        "Other",
    ]


@pytest.mark.parametrize(
    "path",
    ["app/migrations/0002_add_email.py", "db/migrate/20240101_users.rb", "alembic/versions/a1.py"],
)
def test_is_migration(path: str) -> None:
    assert is_migration(path)


@pytest.mark.parametrize("path", ["src/migrations.py", "docs/migration-guide.md", "migrate.py"])
def test_is_not_migration(path: str) -> None:
    assert not is_migration(path)
