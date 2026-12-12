"""Tests for the ``preflight init`` command."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from preflight.cli import EXIT_ERROR, EXIT_OK, app
from preflight.config import CONFIG_FILE_NAME
from preflight.scaffold import default_config_text
from tests.conftest import GitRepo

runner = CliRunner()


class TestConfigFile:
    def test_writes_the_starter_config(self, in_repo: GitRepo) -> None:
        result = runner.invoke(app, ["init"])
        target = in_repo.root / CONFIG_FILE_NAME
        assert result.exit_code == EXIT_OK
        assert result.stdout == f"Wrote {target}\n"
        assert target.read_text(encoding="utf-8") == default_config_text()

    def test_writes_to_the_repository_root_from_a_subdirectory(
        self, in_repo: GitRepo, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        nested = in_repo.root / "src" / "pkg"
        nested.mkdir(parents=True)
        monkeypatch.chdir(nested)
        assert runner.invoke(app, ["init"]).exit_code == EXIT_OK
        assert (in_repo.root / CONFIG_FILE_NAME).is_file()
        assert not (nested / CONFIG_FILE_NAME).exists()

    def test_refuses_to_overwrite_an_existing_config(self, in_repo: GitRepo) -> None:
        in_repo.write(CONFIG_FILE_NAME, 'disable = ["PF006"]\n')
        result = runner.invoke(app, ["init"])
        assert result.exit_code == EXIT_ERROR
        assert "already exists; use --force to overwrite it" in result.stderr
        assert (in_repo.root / CONFIG_FILE_NAME).read_text(encoding="utf-8") == (
            'disable = ["PF006"]\n'
        )

    def test_force_overwrites_an_existing_config(self, in_repo: GitRepo) -> None:
        in_repo.write(CONFIG_FILE_NAME, 'disable = ["PF006"]\n')
        assert runner.invoke(app, ["init", "--force"]).exit_code == EXIT_OK
        assert (in_repo.root / CONFIG_FILE_NAME).read_text(encoding="utf-8") == (
            default_config_text()
        )

    def test_the_written_config_is_accepted_by_check(self, in_repo: GitRepo) -> None:
        runner.invoke(app, ["init"])
        in_repo.stage()
        result = runner.invoke(app, ["check"])
        assert result.exit_code == EXIT_OK
        assert result.stdout == "preflight: no problems in 1 changed file (staged changes).\n"

    def test_outside_a_repository(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_git_env: None
    ) -> None:
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
        result = runner.invoke(app, ["init"])
        assert result.exit_code == EXIT_ERROR
        assert "preflight: error:" in result.stderr
        assert not (tmp_path / CONFIG_FILE_NAME).exists()
