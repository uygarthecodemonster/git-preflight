"""Tests for the positions the benchmark keeps of each tool finding."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmark.dataset import Case, Label
from benchmark.tools import (
    Location,
    locate_detect_secrets,
    locate_gitleaks,
    locate_preflight,
    run_detect_secrets,
    run_gitleaks,
    run_preflight,
)
from benchmark.workspace import materialise
from tests import tokens


class TestLocation:
    def test_single_line(self) -> None:
        assert Location.at("a.py", 3) == Location("a.py", 3, 3)

    def test_range(self) -> None:
        assert Location.at("key.pem", 1, 28) == Location("key.pem", 1, 28)

    def test_an_end_before_the_start_is_ignored(self) -> None:
        assert Location.at("a.py", 5, 0) == Location("a.py", 5, 5)

    def test_paths_use_forward_slashes(self) -> None:
        assert Location.at("data\\repo\\a.py", 1).path == "data/repo/a.py"
        assert Location.at("./a.py", 1).path == "a.py"


def test_preflight_locations() -> None:
    report = json.dumps(
        {
            "findings": [
                {"path": "b.py", "line": 9, "rule_id": "PF003", "severity": "warning"},
                {"path": "a.py", "line": 4, "rule_id": "PF001", "severity": "error"},
                {"path": "a.py", "line": 4, "rule_id": "PF002", "severity": "error"},
                {"path": "a.py", "line": 7, "rule_id": "PF004", "severity": "error"},
                {"path": "big.bin", "line": None, "rule_id": "PF007", "severity": "error"},
            ]
        }
    )
    assert locate_preflight(report, blocking_only=True) == [Location("a.py", 4, 4)]
    assert locate_preflight(report, blocking_only=False) == [
        Location("a.py", 4, 4),
        Location("b.py", 9, 9),
    ]


def test_detect_secrets_locations() -> None:
    report = json.dumps(
        {
            "results": {
                "src\\b.py": [{"type": "Secret Keyword", "line_number": 12}],
                "a.py": [
                    {"type": "AWS Access Key", "line_number": 2},
                    {"type": "Base64 High Entropy String", "line_number": 2},
                    {"type": "Secret Keyword", "line_number": 5},
                ],
            }
        }
    )
    assert locate_detect_secrets(report) == [
        Location("a.py", 2, 2),
        Location("a.py", 5, 5),
        Location("src/b.py", 12, 12),
    ]
    assert locate_detect_secrets('{"results": {}}') == []


def test_gitleaks_locations() -> None:
    report = json.dumps(
        [
            {"RuleID": "private-key", "File": "key.pem", "StartLine": 1, "EndLine": 28},
            {"RuleID": "github-pat", "File": "a.py", "StartLine": 3, "EndLine": 3},
            {"RuleID": "generic-api-key", "File": "a.py", "StartLine": 3},
        ]
    )
    assert locate_gitleaks(report) == [Location("a.py", 3, 3), Location("key.pem", 1, 28)]
    assert locate_gitleaks("") == []


@pytest.fixture
def staged_repo(tmp_path: Path) -> Path:
    content = f'# settings\nNAME = "demo"\nKEY = "{tokens.github_token()}"\n'
    materialise([Case("token", Label.SECRET, "c", "a.py", "n", content)], tmp_path / "repo")
    return tmp_path / "repo"


def test_every_tool_reports_the_line_in_the_file(staged_repo: Path) -> None:
    """The three tools must agree on line numbering, or line scores are skewed."""
    expected = (Location("c001/a.py", 3, 3),)
    assert run_preflight(staged_repo, blocking_only=True).locations == expected
    gitleaks = run_gitleaks(staged_repo)
    if gitleaks.ran:
        assert gitleaks.locations == expected
    detect_secrets = run_detect_secrets(staged_repo)
    if detect_secrets.ran:
        assert detect_secrets.locations == expected
