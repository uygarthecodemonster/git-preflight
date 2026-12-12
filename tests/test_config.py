"""Tests for the configuration model."""

from __future__ import annotations

from preflight.config import Config
from preflight.findings import Severity


class TestDefaults:
    def test_nothing_is_ignored_or_disabled(self) -> None:
        config = Config()
        assert config.ignore == ()
        assert config.disable == frozenset()
        assert config.severity == {}
        assert config.source is None

    def test_default_size_limit_is_500_kb(self) -> None:
        assert Config().max_file_size_kb == 500
        assert Config().max_file_size == 512_000

    def test_every_rule_is_enabled(self) -> None:
        assert Config().is_enabled("PF001")

    def test_severity_falls_back_to_the_rule_default(self) -> None:
        assert Config().severity_for("PF001", Severity.ERROR) is Severity.ERROR


class TestOverrides:
    def test_disabled_rule(self) -> None:
        config = Config(disable=frozenset({"PF006"}))
        assert not config.is_enabled("PF006")
        assert config.is_enabled("PF001")

    def test_severity_override(self) -> None:
        config = Config(severity={"PF006": Severity.ERROR})
        assert config.severity_for("PF006", Severity.WARNING) is Severity.ERROR
        assert config.severity_for("PF001", Severity.WARNING) is Severity.WARNING

    def test_size_limit_converts_to_bytes(self) -> None:
        assert Config(max_file_size_kb=2).max_file_size == 2048
