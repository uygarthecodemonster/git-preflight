"""Tests for the ``preflight init`` command."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from preflight.cli import EXIT_ERROR, EXIT_OK, app
from preflight.config import CONFIG_FILE_NAME
from preflight.scaffold import HOOK_NAME, default_config_text, hook_script
from tests import tokens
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


def commit(repo: GitRepo, *args: str) -> subprocess.CompletedProcess[str]:
    """Run ``git commit`` so that the installed hook fires."""
    return subprocess.run(
        ["git", "commit", "-m", "change", *args],
        cwd=repo.root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


class TestInstallHook:
    def test_installs_the_hook_next_to_the_config(self, in_repo: GitRepo) -> None:
        result = runner.invoke(app, ["init", "--install-hook"])
        hook = in_repo.root / ".git" / "hooks" / HOOK_NAME
        assert result.exit_code == EXIT_OK
        assert f"Wrote {in_repo.root / CONFIG_FILE_NAME}\n" in result.stdout
        assert "Installed pre-commit hook" in result.stdout
        assert hook.read_bytes() == hook_script().encode("utf-8")

    def test_without_the_flag_no_hook_is_installed(self, in_repo: GitRepo) -> None:
        runner.invoke(app, ["init"])
        assert not (in_repo.root / ".git" / "hooks" / HOOK_NAME).exists()

    def test_keeps_an_existing_config(self, in_repo: GitRepo) -> None:
        in_repo.write(CONFIG_FILE_NAME, 'disable = ["PF006"]\n')
        result = runner.invoke(app, ["init", "--install-hook"])
        assert result.exit_code == EXIT_OK
        assert f"Kept existing {in_repo.root / CONFIG_FILE_NAME}\n" in result.stdout
        assert (in_repo.root / CONFIG_FILE_NAME).read_text(encoding="utf-8") == (
            'disable = ["PF006"]\n'
        )
        assert (in_repo.root / ".git" / "hooks" / HOOK_NAME).is_file()

    def test_running_it_again_is_harmless(self, in_repo: GitRepo) -> None:
        runner.invoke(app, ["init", "--install-hook"])
        result = runner.invoke(app, ["init", "--install-hook"])
        assert result.exit_code == EXIT_OK
        assert "Already installed: pre-commit hook" in result.stdout

    def test_refuses_to_replace_an_existing_hook(self, in_repo: GitRepo) -> None:
        existing = in_repo.write(f".git/hooks/{HOOK_NAME}", "#!/bin/sh\nmake lint\n")
        result = runner.invoke(app, ["init", "--install-hook"])
        assert result.exit_code == EXIT_ERROR
        assert "already exists; use --force to overwrite it" in result.stderr
        assert existing.read_text(encoding="utf-8") == "#!/bin/sh\nmake lint\n"

    def test_a_refused_hook_leaves_no_config_behind(self, in_repo: GitRepo) -> None:
        in_repo.write(f".git/hooks/{HOOK_NAME}", "#!/bin/sh\nmake lint\n")
        runner.invoke(app, ["init", "--install-hook"])
        assert not (in_repo.root / CONFIG_FILE_NAME).exists()

    def test_force_replaces_an_existing_hook(self, in_repo: GitRepo) -> None:
        existing = in_repo.write(f".git/hooks/{HOOK_NAME}", "#!/bin/sh\nmake lint\n")
        result = runner.invoke(app, ["init", "--install-hook", "--force"])
        assert result.exit_code == EXIT_OK
        assert existing.read_bytes() == hook_script().encode("utf-8")


class TestInstalledHookRuns:
    """The hook is exercised through ``git commit``, the way a developer meets it."""

    def test_blocks_a_commit_that_adds_a_secret(self, in_repo: GitRepo) -> None:
        runner.invoke(app, ["init", "--install-hook"])
        in_repo.write("settings.py", f'KEY = "{tokens.aws_access_key_id()}"\n')
        in_repo.stage()
        result = commit(in_repo)
        assert result.returncode != 0
        assert "PF001" in result.stdout + result.stderr
        assert in_repo.git("rev-list", "--all").strip() == ""

    def test_lets_a_clean_commit_through(self, in_repo: GitRepo) -> None:
        runner.invoke(app, ["init", "--install-hook"])
        in_repo.write("README.md", "# Project\n")
        in_repo.stage()
        result = commit(in_repo)
        assert result.returncode == 0, result.stdout + result.stderr
        assert len(in_repo.git("rev-list", "--all").split()) == 1

    def test_sees_the_changes_of_commit_dash_a(self, in_repo: GitRepo) -> None:
        in_repo.write("settings.py", "KEY = None\n")
        in_repo.commit("initial")
        runner.invoke(app, ["init", "--install-hook"])
        in_repo.write("settings.py", f'KEY = "{tokens.aws_access_key_id()}"\n')
        result = commit(in_repo, "--all")
        assert result.returncode != 0
        assert "PF001" in result.stdout + result.stderr

    def test_no_verify_skips_the_hook(self, in_repo: GitRepo) -> None:
        runner.invoke(app, ["init", "--install-hook"])
        in_repo.write("settings.py", f'KEY = "{tokens.aws_access_key_id()}"\n')
        in_repo.stage()
        assert commit(in_repo, "--no-verify").returncode == 0
