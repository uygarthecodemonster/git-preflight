"""Tests for the configuration model."""

from __future__ import annotations

from pathlib import Path

import pytest

from preflight.config import Config, ConfigError, load_config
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


FULL = """\
ignore = ["docs/**", "*.min.js"]
disable = ["PF006", "pf005"]
max_file_size_kb = 1024

[severity]
PF003 = "error"
pf010 = "info"
"""


def _write(tmp_path: Path, text: str, name: str = ".preflight.toml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


class TestLoadConfig:
    def test_defaults_without_a_config_file(self, tmp_path: Path) -> None:
        assert load_config(tmp_path) == Config()

    def test_every_setting_is_read(self, tmp_path: Path) -> None:
        path = _write(tmp_path, FULL)
        config = load_config(tmp_path)
        assert config.ignore == ("docs/**", "*.min.js")
        assert config.disable == {"PF005", "PF006"}
        assert config.severity == {"PF003": Severity.ERROR, "PF010": Severity.INFO}
        assert config.max_file_size_kb == 1024
        assert config.source == path

    def test_empty_file_gives_the_defaults(self, tmp_path: Path) -> None:
        path = _write(tmp_path, "")
        assert load_config(tmp_path) == Config(source=path)

    def test_explicit_path_wins_over_the_repository_file(self, tmp_path: Path) -> None:
        _write(tmp_path, 'disable = ["PF006"]')
        other = _write(tmp_path, 'disable = ["PF005"]', "strict.toml")
        assert load_config(tmp_path, other).disable == {"PF005"}

    def test_explicit_path_must_exist(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="config file not found"):
            load_config(tmp_path, tmp_path / "missing.toml")


class TestInvalidConfig:
    @pytest.mark.parametrize(
        ("text", "message"),
        [
            ("ignore = [", "invalid TOML"),
            ("ignroe = []", "unknown setting 'ignroe'"),
            ("[tool.preflight]\nignore = []", "unknown setting 'tool'"),
            ('ignore = "docs/**"', "'ignore' must be a list of non-empty strings"),
            ("ignore = [1]", "'ignore' must be a list of non-empty strings"),
            ('ignore = [""]', "'ignore' must be a list of non-empty strings"),
            ('disable = "PF006"', "'disable' must be a list of non-empty strings"),
            ('disable = ["PF999"]', "unknown rule ID 'PF999' in 'disable'"),
            ('severity = "error"', "'severity' must be a table"),
            ('[severity]\nPF999 = "error"', "unknown rule ID 'PF999' in 'severity'"),
            (
                '[severity]\nPF006 = "fatal"',
                "severity for PF006 must be one of: error, warning, info",
            ),
            ("[severity]\nPF006 = 1", "severity for PF006 must be one of"),
            ("max_file_size_kb = 0", "'max_file_size_kb' must be a positive integer"),
            ("max_file_size_kb = -5", "'max_file_size_kb' must be a positive integer"),
            ("max_file_size_kb = 1.5", "'max_file_size_kb' must be a positive integer"),
            ('max_file_size_kb = "500"', "'max_file_size_kb' must be a positive integer"),
            ("max_file_size_kb = true", "'max_file_size_kb' must be a positive integer"),
        ],
    )
    def test_error_names_the_file_and_the_problem(
        self, tmp_path: Path, text: str, message: str
    ) -> None:
        path = _write(tmp_path, text)
        with pytest.raises(ConfigError) as error:
            load_config(tmp_path)
        assert str(path) in str(error.value)
        assert message in str(error.value)

    def test_unreadable_file_is_a_config_error(self, tmp_path: Path) -> None:
        directory = tmp_path / "config.toml"
        directory.mkdir()
        with pytest.raises(ConfigError, match="config file not found"):
            load_config(tmp_path, directory)

    def test_invalid_utf8_is_a_config_error(self, tmp_path: Path) -> None:
        path = tmp_path / ".preflight.toml"
        path.write_bytes(b'ignore = ["\xff\xfe"]')
        with pytest.raises(ConfigError, match="invalid TOML"):
            load_config(tmp_path)


PYPROJECT = """\
[project]
name = "demo"

[tool.preflight]
disable = ["PF006"]
max_file_size_kb = 250

[tool.preflight.severity]
PF005 = "error"
"""


class TestPyproject:
    def test_tool_table_is_read(self, tmp_path: Path) -> None:
        path = _write(tmp_path, PYPROJECT, "pyproject.toml")
        config = load_config(tmp_path)
        assert config.disable == {"PF006"}
        assert config.max_file_size_kb == 250
        assert config.severity == {"PF005": Severity.ERROR}
        assert config.source == path

    def test_pyproject_without_the_table_gives_the_defaults(self, tmp_path: Path) -> None:
        _write(tmp_path, '[project]\nname = "demo"\n', "pyproject.toml")
        assert load_config(tmp_path) == Config()

    def test_dedicated_file_wins_over_pyproject(self, tmp_path: Path) -> None:
        _write(tmp_path, PYPROJECT, "pyproject.toml")
        dedicated = _write(tmp_path, 'disable = ["PF005"]')
        config = load_config(tmp_path)
        assert config.disable == {"PF005"}
        assert config.source == dedicated

    def test_explicit_pyproject_path(self, tmp_path: Path) -> None:
        elsewhere = tmp_path / "other"
        elsewhere.mkdir()
        path = _write(elsewhere, PYPROJECT, "pyproject.toml")
        assert load_config(tmp_path, path).disable == {"PF006"}

    def test_explicit_pyproject_without_the_table_gives_the_defaults(self, tmp_path: Path) -> None:
        path = _write(tmp_path, '[project]\nname = "demo"\n', "pyproject.toml")
        assert load_config(tmp_path, path) == Config(source=path)

    @pytest.mark.parametrize(
        ("text", "message"),
        [
            ("[tool]\npreflight = 3\n", "[tool.preflight] must be a table"),
            ("[tool.preflight]\nignroe = []\n", "unknown setting 'ignroe'"),
            ("[tool.preflight\n", "invalid TOML"),
        ],
    )
    def test_invalid_table_is_reported(self, tmp_path: Path, text: str, message: str) -> None:
        path = _write(tmp_path, text, "pyproject.toml")
        with pytest.raises(ConfigError) as error:
            load_config(tmp_path)
        assert str(path) in str(error.value)
        assert message in str(error.value)

    def test_tool_that_is_not_a_table_is_ignored(self, tmp_path: Path) -> None:
        _write(tmp_path, 'tool = "x"\n', "pyproject.toml")
        assert load_config(tmp_path) == Config()
