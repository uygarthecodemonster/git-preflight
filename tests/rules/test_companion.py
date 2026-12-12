"""Tests for PF010, the missing test companion rule."""

from __future__ import annotations

import pytest

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.parser import parse_diff
from preflight.rules import RuleContext
from preflight.rules.companion import MissingTestRule
from tests.helpers import added_file, binary_file, modified_file

BODY = ["def login():", "    return True"]


def _run(file: DiffFile, *others: DiffFile) -> list[Finding]:
    return list(MissingTestRule().check_file(file, RuleContext(files=(file, *others))))


def test_new_source_file_without_a_test_is_reported() -> None:
    (finding,) = _run(added_file("src/auth/login.py", BODY))
    assert finding.rule_id == "PF010"
    assert finding.severity is Severity.WARNING
    assert finding.line is None
    assert finding.message == (
        "New source file has no matching test change (expected tests/test_login.py)"
    )


@pytest.mark.parametrize(
    ("source", "test"),
    [
        ("src/auth/login.py", "tests/test_login.py"),
        ("src/auth/login.py", "tests/auth/test_auth_login.py"),
        ("src/auth/login.py", "src/auth/login_test.py"),
        ("auth/login.go", "auth/login_test.go"),
        ("src/login.ts", "src/login.test.ts"),
        ("src/UserLogin.tsx", "src/__tests__/user-login.spec.tsx"),
        ("lib/user_login.rb", "spec/user_login_spec.rb"),
        ("src/main/java/UserLogin.java", "src/test/java/UserLoginTest.java"),
        ("src/auth/login.py", "tests/fixtures/login_cases.json"),
    ],
)
def test_added_test_satisfies_the_rule(source: str, test: str) -> None:
    assert _run(added_file(source, BODY), added_file(test, ["..."])) == []


def test_modified_test_satisfies_the_rule() -> None:
    test = modified_file("tests/test_login.py", added=["def test_new(): ..."])
    assert _run(added_file("src/auth/login.py", BODY), test) == []


def test_unrelated_test_does_not_satisfy_the_rule() -> None:
    other = added_file("tests/test_logout.py", ["..."])
    assert len(_run(added_file("src/auth/login.py", BODY), other)) == 1


def test_deleted_test_does_not_satisfy_the_rule() -> None:
    diff = (
        "diff --git a/tests/test_login.py b/tests/test_login.py\ndeleted file mode 100644\n"
        "--- a/tests/test_login.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
    )
    (deleted,) = parse_diff(diff)
    assert len(_run(added_file("src/auth/login.py", BODY), deleted)) == 1


def test_source_file_with_the_same_stem_is_not_a_test() -> None:
    other = added_file("src/admin/login.py", BODY)
    assert len(_run(added_file("src/auth/login.py", BODY), other)) == 1


@pytest.mark.parametrize(
    "path",
    [
        "src/pkg/__init__.py",
        "src/pkg/__main__.py",
        "setup.py",
        "web/vite.config.ts",
        "web/types/api.d.ts",
        "docs/conf.py",
        "scripts/release.py",
        "db/migrations/0002_add_user.py",
        "README.md",
        "config/settings.yaml",
        "tests/test_login.py",
        "tests/helpers.py",
    ],
)
def test_files_that_need_no_test_are_exempt(path: str) -> None:
    assert _run(added_file(path, BODY)) == []


def test_modified_source_file_is_not_new() -> None:
    assert _run(modified_file("src/auth/login.py", added=BODY)) == []


def test_empty_and_binary_files_are_exempt() -> None:
    assert _run(added_file("src/auth/login.py", [])) == []
    assert _run(binary_file("src/auth/login.py")) == []


@pytest.mark.parametrize(
    ("path", "suggestion"),
    [
        ("auth/login.go", "auth/login_test.go"),
        ("src/login.ts", "src/login.test.ts"),
        ("src/Login.JSX", "src/Login.test.jsx"),
        ("lib/login.rb", "spec/login_spec.rb"),
        ("src/Login.java", "LoginTest.java"),
        ("src/login.c", "a test for login.c"),
    ],
)
def test_suggestion_follows_the_language_convention(path: str, suggestion: str) -> None:
    (finding,) = _run(added_file(path, BODY))
    assert finding.message.endswith(f"(expected {suggestion})")
