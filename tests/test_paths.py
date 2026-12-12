"""Tests for path classification."""

from __future__ import annotations

import pytest

from preflight.paths import is_lockfile, is_source_file, is_test_path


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
