"""Tests for the files written by ``preflight init``."""

from __future__ import annotations

import os
import shlex
import sys
import tomllib
from pathlib import Path

import pytest

from preflight.config import CONFIG_FILE_NAME, Config, load_config, parse_config
from preflight.rules import all_rules
from preflight.scaffold import (
    HOOK_NAME,
    ScaffoldError,
    default_config_text,
    hook_script,
    install_hook,
    write_config,
)
from tests.conftest import GitRepo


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


class TestHookScript:
    def test_is_a_posix_shell_script(self) -> None:
        script = hook_script()
        assert script.startswith("#!/bin/sh\n")
        assert "\r" not in script
        assert script.endswith("exit 1\n")

    def test_prefers_preflight_from_the_path(self) -> None:
        script = hook_script("/usr/bin/python3")
        assert script.index("exec preflight check") < script.index("-m preflight check")

    def test_falls_back_to_the_installing_interpreter(self) -> None:
        script = hook_script("/opt/venv/bin/python")
        assert "if [ -x /opt/venv/bin/python ]; then" in script
        assert "exec /opt/venv/bin/python -m preflight check" in script

    def test_defaults_to_the_running_interpreter(self) -> None:
        assert Path(sys.executable).as_posix() in hook_script()

    @pytest.mark.skipif(os.name != "nt", reason="backslash is a path separator only on Windows")
    def test_windows_path_is_written_with_forward_slashes(self) -> None:
        script = hook_script(r"C:\Tools\venv\Scripts\python.exe")
        assert "exec C:/Tools/venv/Scripts/python.exe -m preflight check" in script
        assert "\\" not in script

    def test_path_with_spaces_and_quotes_is_shell_quoted(self) -> None:
        script = hook_script("/home/o'neil/my venv/bin/python")
        quoted = shlex.quote("/home/o'neil/my venv/bin/python")
        assert f"if [ -x {quoted} ]; then" in script
        assert f"exec {quoted} -m preflight check" in script

    def test_says_how_to_skip_it(self) -> None:
        assert "git commit --no-verify" in hook_script()


class TestInstallHook:
    def test_writes_an_executable_hook(self, repo: GitRepo) -> None:
        path, written = install_hook(repo.root)
        assert written
        assert path.resolve() == (repo.root / ".git" / "hooks" / HOOK_NAME).resolve()
        assert path.read_bytes() == hook_script().encode("utf-8")
        if os.name != "nt":
            assert path.stat().st_mode & 0o111 == 0o111

    def test_installing_twice_changes_nothing(self, repo: GitRepo) -> None:
        install_hook(repo.root)
        path, written = install_hook(repo.root)
        assert not written
        assert path.read_bytes() == hook_script().encode("utf-8")

    def test_refuses_to_replace_a_foreign_hook(self, repo: GitRepo) -> None:
        existing = repo.write(f".git/hooks/{HOOK_NAME}", "#!/bin/sh\nmake lint\n")
        with pytest.raises(ScaffoldError, match="already exists; use --force"):
            install_hook(repo.root)
        assert existing.read_text(encoding="utf-8") == "#!/bin/sh\nmake lint\n"

    def test_refuses_to_replace_a_hook_from_another_interpreter(self, repo: GitRepo) -> None:
        install_hook(repo.root, python="/somewhere/else/python")
        with pytest.raises(ScaffoldError, match="already exists"):
            install_hook(repo.root)

    def test_force_replaces_an_existing_hook(self, repo: GitRepo) -> None:
        existing = repo.write(f".git/hooks/{HOOK_NAME}", "#!/bin/sh\nmake lint\n")
        path, written = install_hook(repo.root, force=True)
        assert written
        assert path.resolve() == existing.resolve()
        assert existing.read_bytes() == hook_script().encode("utf-8")

    def test_honours_a_custom_hooks_path(self, repo: GitRepo) -> None:
        repo.git("config", "core.hooksPath", ".githooks")
        path, _ = install_hook(repo.root)
        assert path.resolve() == (repo.root / ".githooks" / HOOK_NAME).resolve()
        assert path.is_file()

    def test_unwritable_location_is_reported(self, repo: GitRepo) -> None:
        repo.write("blocker", "a file where a directory is needed\n")
        repo.git("config", "core.hooksPath", "blocker/hooks")
        with pytest.raises(ScaffoldError, match="cannot write"):
            install_hook(repo.root)
