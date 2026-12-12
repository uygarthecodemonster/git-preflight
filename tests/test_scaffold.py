"""Tests for the files written by ``preflight init``."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from preflight.config import CONFIG_FILE_NAME, Config, load_config, parse_config
from preflight.rules import all_rules
from preflight.scaffold import ScaffoldError, default_config_text, write_config


class TestDefaultConfigText:
    def test_parses_to_exactly_the_defaults(self) -> None:
        source = Path(CONFIG_FILE_NAME)
        config = parse_config(tomllib.loads(default_config_text()), source)
        assert config == Config(source=source)

    def test_documents_every_setting(self) -> None:
        text = default_config_text()
        for setting in ("ignore = []", "disable = []", "max_file_size_kb = 500", "[severity]"):
            assert f"\n{setting}\n" in text

    def test_lists_every_rule_with_its_default_level(self) -> None:
        text = default_config_text()
        for rule in all_rules():
            (row,) = [line for line in text.splitlines() if line.startswith(f"#   {rule.id} ")]
            assert rule.default_severity.value in row
            assert rule.name in row

    def test_commented_examples_are_valid_settings(self) -> None:
        lines = default_config_text().splitlines()
        examples = [line.removeprefix("# Example: ") for line in lines if "Example:" in line]
        overrides = [line.removeprefix("# ") for line in lines if line.startswith("# PF")]
        assert len(examples) == 2
        assert len(overrides) == 2
        text = "\n".join([*examples, "[severity]", *overrides])
        config = parse_config(tomllib.loads(text), Path(CONFIG_FILE_NAME))
        assert config.ignore == ("vendor/**", "*.min.js", "docs/generated/")
        assert config.disable == {"PF006", "PF010"}
        assert set(config.severity) == {"PF005", "PF006"}

    def test_is_ascii_and_ends_with_one_newline(self) -> None:
        text = default_config_text()
        assert text.isascii()
        assert text.endswith("\n")
        assert not text.endswith("\n\n")

    def test_rule_table_fits_a_terminal_without_wrapping(self) -> None:
        assert max(len(line) for line in default_config_text().splitlines()) <= 120


class TestWriteConfig:
    def test_writes_a_file_the_loader_accepts(self, tmp_path: Path) -> None:
        path = write_config(tmp_path)
        assert path == tmp_path / CONFIG_FILE_NAME
        assert load_config(tmp_path) == Config(source=path)

    def test_uses_lf_line_endings(self, tmp_path: Path) -> None:
        data = write_config(tmp_path).read_bytes()
        assert b"\r" not in data
        assert data.decode("utf-8") == default_config_text()

    def test_refuses_to_overwrite(self, tmp_path: Path) -> None:
        existing = tmp_path / CONFIG_FILE_NAME
        existing.write_text('disable = ["PF006"]\n', encoding="utf-8")
        with pytest.raises(ScaffoldError, match="already exists; use --force"):
            write_config(tmp_path)
        assert existing.read_text(encoding="utf-8") == 'disable = ["PF006"]\n'

    def test_force_overwrites(self, tmp_path: Path) -> None:
        existing = tmp_path / CONFIG_FILE_NAME
        existing.write_text('disable = ["PF006"]\n', encoding="utf-8")
        write_config(tmp_path, force=True)
        assert existing.read_text(encoding="utf-8") == default_config_text()

    def test_unwritable_target_is_reported(self, tmp_path: Path) -> None:
        with pytest.raises(ScaffoldError, match="cannot write"):
            write_config(tmp_path / "missing")
