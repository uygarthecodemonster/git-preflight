"""Tests for PF001, the known token format rule."""

from __future__ import annotations

import pytest

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.rules import RuleContext
from preflight.rules.secrets import KnownTokenRule
from tests import tokens
from tests.helpers import added_file, binary_file, modified_file


def _run(file: DiffFile) -> list[Finding]:
    return list(KnownTokenRule().check_file(file, RuleContext(files=(file,))))


def _messages(path: str, line: str) -> list[str]:
    return [finding.message for finding in _run(added_file(path, [line]))]


class TestRule:
    def test_finding_shape_and_redaction(self) -> None:
        key = tokens.aws_access_key_id()
        (finding,) = _run(added_file("config.py", ["x = 1", f'AWS_KEY = "{key}"']))
        assert finding.rule_id == "PF001"
        assert finding.severity is Severity.ERROR
        assert finding.line == 2
        assert finding.message == "AWS access key ID detected"
        assert finding.snippet == 'AWS_KEY = "AKIA****"'
        assert key not in str(finding)

    def test_every_token_on_a_line_is_reported_and_redacted(self) -> None:
        first, second = tokens.aws_access_key_id("a"), tokens.aws_access_key_id("b")
        findings = _run(added_file("config.py", [f"keys = ['{first}', '{second}']"]))
        assert len(findings) == 2
        assert {finding.snippet for finding in findings} == {"keys = ['AKIA****', 'AKIA****']"}

    def test_only_added_lines_are_checked(self) -> None:
        key = tokens.aws_access_key_id()
        file = modified_file("config.py", context=[f"old = '{key}'"], removed=[f"gone = '{key}'"])
        assert _run(file) == []

    def test_binary_files_are_skipped(self) -> None:
        assert _run(binary_file("config.py")) == []


class TestAwsAccessKeyId:
    @pytest.mark.parametrize("prefix", ["AKIA", "ASIA", "ABIA", "ACCA"])
    def test_key_types(self, prefix: str) -> None:
        key = tokens.aws_access_key_id(prefix=prefix)
        assert _messages(".env", f"AWS_ACCESS_KEY_ID={key}") == ["AWS access key ID detected"]

    @pytest.mark.parametrize(
        "template",
        ['key = "{}"', "aws_access_key_id: {}", "export AWS_ACCESS_KEY_ID={}", "<key>{}</key>"],
    )
    def test_surrounding_syntax(self, template: str) -> None:
        line = template.format(tokens.aws_access_key_id())
        assert _messages("settings.txt", line) == ["AWS access key ID detected"]

    def test_wrong_length_is_not_a_key(self) -> None:
        key = tokens.aws_access_key_id()
        assert _messages(".env", f"ID={key[:-1]}") == []
        assert _messages(".env", f"ID={key}A") == []

    def test_key_inside_a_longer_word_is_not_a_key(self) -> None:
        key = tokens.aws_access_key_id()
        assert _messages(".env", f"ID=X{key}") == []
        assert _messages(".env", f"ID={key}_SUFFIX") == []

    def test_lower_case_is_not_a_key(self) -> None:
        assert _messages(".env", f"ID={tokens.aws_access_key_id().lower()}") == []
