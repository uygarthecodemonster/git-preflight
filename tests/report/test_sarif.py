"""Tests for the SARIF report.

The assertions follow the constraints of the SARIF 2.1.0 schema and the
additional requirements GitHub Code Scanning documents for uploads.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

from preflight import __version__
from preflight.findings import Finding, Severity
from preflight.git import DiffSource
from preflight.report.sarif import build_sarif, render_sarif
from preflight.rules import all_rules
from preflight.runner import CheckResult
from tests.helpers import added_file

FILES = (added_file("src/app.py", ["x"]),)
SECRET = Finding(
    rule_id="PF001",
    severity=Severity.ERROR,
    path="src/settings.py",
    line=12,
    message="AWS access key ID detected",
    snippet='AWS_KEY = "AKIA****"',
    fix="Remove the secret.",
)
NO_TEST = Finding(
    rule_id="PF010",
    severity=Severity.WARNING,
    path="my docs/café #1.py",
    line=None,
    message="New source file has no matching test change",
)
NOTE = Finding(rule_id="PF006", severity=Severity.INFO, path="README.md", line=3, message="Note")


def _sarif(*findings: Finding) -> dict[str, Any]:
    return build_sarif(CheckResult(DiffSource(), FILES, findings))


def _results(*findings: Finding) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = _sarif(*findings)["runs"][0]["results"]
    return results


def test_log_has_the_required_top_level_properties() -> None:
    sarif = _sarif()
    assert sarif["version"] == "2.1.0"
    assert sarif["$schema"] == "https://json.schemastore.org/sarif-2.1.0.json"
    assert len(sarif["runs"]) == 1
    assert sarif["runs"][0]["results"] == []


def test_driver_describes_the_tool_and_every_rule() -> None:
    driver = _sarif()["runs"][0]["tool"]["driver"]
    assert driver["name"] == "git-preflight"
    assert driver["version"] == driver["semanticVersion"] == __version__
    assert [rule["id"] for rule in driver["rules"]] == [rule.id for rule in all_rules()]
    for rule in driver["rules"]:
        assert rule["name"].isalpha()
        assert rule["name"][0].isupper()
        assert rule["shortDescription"]["text"]
        assert rule["fullDescription"]["text"]
        assert rule["help"]["text"]
        assert rule["defaultConfiguration"]["level"] in {"error", "warning", "note"}


def test_result_with_a_line() -> None:
    (result,) = _results(SECRET)
    assert result["ruleId"] == "PF001"
    assert result["level"] == "error"
    assert result["message"] == {"text": "AWS access key ID detected. Remove the secret."}
    assert result["locations"] == [
        {
            "physicalLocation": {
                "artifactLocation": {"uri": "src/settings.py", "uriBaseId": "%SRCROOT%"},
                "region": {"startLine": 12, "snippet": {"text": 'AWS_KEY = "AKIA****"'}},
            }
        }
    ]


def test_file_level_result_has_no_region_and_an_encoded_uri() -> None:
    (result,) = _results(NO_TEST)
    location = result["locations"][0]["physicalLocation"]
    assert "region" not in location
    assert location["artifactLocation"]["uri"] == "my%20docs/caf%C3%A9%20%231.py"
    assert result["message"] == {"text": "New source file has no matching test change"}


def test_severities_map_to_sarif_levels() -> None:
    levels = [result["level"] for result in _results(SECRET, NO_TEST, NOTE)]
    assert levels == ["error", "warning", "note"]


def test_result_without_a_snippet_has_only_a_start_line() -> None:
    (result,) = _results(NOTE)
    assert result["locations"][0]["physicalLocation"]["region"] == {"startLine": 3}


def test_rule_index_points_at_the_matching_rule() -> None:
    sarif = _sarif(SECRET, NO_TEST, NOTE)
    rules = sarif["runs"][0]["tool"]["driver"]["rules"]
    for result in sarif["runs"][0]["results"]:
        assert rules[result["ruleIndex"]]["id"] == result["ruleId"]


def test_unregistered_rule_has_no_rule_index() -> None:
    (result,) = _results(replace(SECRET, rule_id="PF900"))
    assert "ruleIndex" not in result


def test_fingerprint_survives_a_line_move_but_not_a_content_change() -> None:
    def fingerprint(finding: Finding) -> str:
        (result,) = _results(finding)
        value: str = result["partialFingerprints"]["preflightFinding/v1"]
        return value

    original = fingerprint(SECRET)
    assert len(original) == 32
    assert fingerprint(replace(SECRET, line=40)) == original
    assert fingerprint(replace(SECRET, snippet="OTHER = 1")) != original
    assert fingerprint(replace(SECRET, path="other.py")) != original
    assert fingerprint(replace(SECRET, rule_id="PF002")) != original


def test_rendered_document_is_ascii_json() -> None:
    text = render_sarif(CheckResult(DiffSource(), FILES, (SECRET, NO_TEST)))
    assert text.isascii()
    assert json.loads(text) == _sarif(SECRET, NO_TEST)
