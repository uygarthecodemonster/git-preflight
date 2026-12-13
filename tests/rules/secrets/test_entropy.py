"""Tests for PF003, the high-entropy string rule."""

from __future__ import annotations

import string

import pytest

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.rules import RuleContext
from preflight.rules.secrets import HighEntropyRule
from preflight.rules.secrets.entropy import looks_random
from tests import tokens
from tests.helpers import added_file, modified_file

BASE64 = string.ascii_letters + string.digits + "+/"
SECRET = tokens.pseudo_random(40, seed="entropy")


def _run(file: DiffFile) -> list[Finding]:
    return list(HighEntropyRule().check_file(file, RuleContext(files=(file,))))


def test_finding_shape_and_redaction() -> None:
    (finding,) = _run(added_file("client.py", [f'session = connect("{SECRET}")']))
    assert finding.rule_id == "PF003"
    assert finding.severity is Severity.WARNING
    assert finding.line == 1
    assert finding.message == "High-entropy string, possibly a secret"
    assert finding.snippet == f'session = connect("{SECRET[:4]}****")'
    assert SECRET not in str(finding)


@pytest.mark.parametrize(
    ("path", "template"),
    [
        ("client.py", 'client = Client("{}")'),
        ("client.py", "HEADERS = {{'X-Auth': '{}'}}"),
        ("app.js", "const client = new Client(`{}`);"),
        ("main.go", 'client := NewClient("{}")'),
        ("config.yaml", "upstream_auth: {}"),
        (".env", "UPSTREAM={}"),
        ("deploy.sh", "UPSTREAM={}  "),
    ],
)
def test_flagged(path: str, template: str) -> None:
    assert len(_run(added_file(path, [template.format(SECRET)]))) == 1


def test_base64_with_padding_is_flagged() -> None:
    value = tokens.pseudo_random(43, BASE64, "padded") + "="
    (finding,) = _run(added_file("client.py", [f'KEY_MATERIAL = "{value}"']))
    assert finding.snippet == f'KEY_MATERIAL = "{value[:4]}****"'


@pytest.mark.parametrize(
    "value",
    [
        "getUserProfileSettingsFromDatabaseV2",
        "MyCompanyInternalServiceClientV1Beta2",
        "UserAccountServiceImplementationTest2",
        "ThisIsAVeryLongClassNameForTesting123",
        "src/components/Header2/IndexPageLayout",
        "com/example/app/v2/UserAccountController",
        "feature/JIRA-1234-add-login-page-to-app",
        "Team_Alpha_Sprint_23_Retrospective_Notes",
        "this-is-a-long-kebab-case-identifier-v2",
        "THIS_IS_A_LONG_CONSTANT_NAME_NUMBER_42",
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "0x71C7656EC7ab88b098defB751B7401B5f6d8976F",
        "123e4567-e89b-12d3-a456-426614174000",
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef0123",
    ],
)
def test_identifiers_digests_and_ids_are_not_flagged(value: str) -> None:
    assert not looks_random(value)
    assert _run(added_file("client.py", [f'value = "{value}"'])) == []


@pytest.mark.parametrize(
    "template",
    [
        '"integrity": "sha512-{}"',
        'EXPECTED_SHA256 = "{}"',
        'checksum = "{}"',
        'etag = "{}"',
        'ICON = "data:image/png;base64,{}"',
        'logo_base64 = "{}"',
        'PUBLIC_KEY = "{}"',
        'certificate = "{}"',
        'nonce = "{}"',
    ],
)
def test_benign_context_is_not_flagged(template: str) -> None:
    assert _run(added_file("client.py", [template.format(SECRET)])) == []


def test_short_and_very_long_strings_are_not_flagged() -> None:
    short = tokens.pseudo_random(31, seed="short")
    long = tokens.pseudo_random(101, seed="long")
    assert _run(added_file("client.py", [f'a = "{short}"', f'b = "{long}"'])) == []


def test_unquoted_value_in_source_code_is_not_flagged() -> None:
    assert _run(added_file("client.py", [f"value = {SECRET}"])) == []


def test_string_with_other_characters_is_not_a_candidate() -> None:
    assert _run(added_file("client.py", [f'value = "{SECRET[:20]} {SECRET[20:]}"'])) == []


def test_values_reported_by_more_specific_rules_are_left_to_them() -> None:
    lines = [f'key = "{tokens.github_token()}"', f'api_key = "{SECRET}"']
    assert _run(added_file("client.py", lines)) == []


def test_placeholders_are_not_flagged() -> None:
    value = "YourApiKey" + tokens.pseudo_random(30, seed="placeholder")
    assert _run(added_file("client.py", [f'client = Client("{value}")'])) == []


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_client.py",
        "tests/fixtures/payload.json",
        "package-lock.json",
        "go.sum",
        "static/app.min.js",
        "static/app.js.map",
        "certs/server.pem",
        "notebooks/analysis.ipynb",
    ],
)
def test_generated_and_test_files_are_skipped(path: str) -> None:
    assert _run(added_file(path, [f'value = "{SECRET}"'])) == []


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/test_client.py", 1),
        ("tests/fixtures/payload.json", 1),
        ("package-lock.json", 0),
        ("static/app.min.js", 0),
    ],
)
def test_include_tests_checks_test_files_but_not_generated_ones(path: str, expected: int) -> None:
    file = added_file(path, [f'value = "{SECRET}"'])
    context = RuleContext(files=(file,), include_tests=True)
    assert len(list(HighEntropyRule().check_file(file, context))) == expected


def test_only_added_lines_are_checked() -> None:
    line = f'client = Client("{SECRET}")'
    assert _run(modified_file("client.py", context=[line], removed=[line], added=["x = 1"])) == []


def test_most_random_tokens_look_random() -> None:
    for length in (32, 40, 64):
        samples = [tokens.pseudo_random(length, seed=f"{length}-{index}") for index in range(200)]
        detected = sum(looks_random(sample) for sample in samples)
        assert detected / len(samples) > 0.85
