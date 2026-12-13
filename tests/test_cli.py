"""Tests for the command-line interface and its exit codes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer import rich_utils
from typer.testing import CliRunner

from preflight import __version__, cli
from preflight.cli import EXIT_ERROR, EXIT_FINDINGS, EXIT_OK, app
from tests import tokens
from tests.conftest import GitRepo
from tests.helpers import plain_text

runner = CliRunner()


def invoke(*args: str) -> tuple[int, str]:
    """Run the CLI in-process and return its exit code and combined output."""
    result = runner.invoke(app, list(args))
    return result.exit_code, result.output


def stage_secret(repo: GitRepo, path: str = "settings.py") -> None:
    repo.write(path, f'KEY = "{tokens.aws_access_key_id()}"\n')
    repo.stage(path)


def stage_todo(repo: GitRepo, path: str = "notes.md") -> None:
    repo.write(path, "<!-- TODO: finish -->\n")
    repo.stage(path)


class TestExitCodes:
    def test_nothing_staged_passes(self, in_repo: GitRepo) -> None:
        code, output = invoke("check")
        assert code == EXIT_OK
        assert output == "preflight: nothing to check, no staged changes.\n"

    def test_clean_change_passes(self, in_repo: GitRepo) -> None:
        in_repo.write("README.md", "# Project\n")
        in_repo.stage()
        code, output = invoke("check")
        assert code == EXIT_OK
        assert output == "preflight: no problems in 1 changed file (staged changes).\n"

    def test_error_finding_blocks(self, in_repo: GitRepo) -> None:
        stage_secret(in_repo)
        code, output = invoke("check")
        assert code == EXIT_FINDINGS
        assert "PF001" in output
        assert 'KEY = "AKIA****"' in output
        assert "1 problem" not in output  # PF010 is reported as well
        assert "2 problems (1 error, 1 warning) in 1 of 1 changed file" in output

    def test_warning_alone_does_not_block(self, in_repo: GitRepo) -> None:
        stage_todo(in_repo)
        code, output = invoke("check")
        assert code == EXIT_OK
        assert "PF006" in output

    def test_strict_makes_warnings_block(self, in_repo: GitRepo) -> None:
        stage_todo(in_repo)
        assert invoke("check", "--strict")[0] == EXIT_FINDINGS

    def test_strict_passes_a_clean_change(self, in_repo: GitRepo) -> None:
        in_repo.write("README.md", "# Project\n")
        in_repo.stage()
        assert invoke("check", "--strict")[0] == EXIT_OK

    def test_include_tests_blocks_on_a_named_secret_in_a_fixture(self, in_repo: GitRepo) -> None:
        in_repo.write("tests/fixtures/settings.py", f'password = "{tokens.pseudo_random(20)}"\n')
        in_repo.stage()
        assert invoke("check")[0] == EXIT_OK
        code, output = invoke("check", "--include-tests")
        assert code == EXIT_FINDINGS
        assert "PF002" in output


class TestComparisonModes:
    @pytest.fixture
    def worked(self, in_repo: GitRepo) -> GitRepo:
        """A commit on main, a secret committed on a branch, a TODO unstaged."""
        in_repo.write("notes.md", "plain\n")
        in_repo.commit("initial")
        in_repo.git("checkout", "-q", "-b", "feature")
        in_repo.write("settings.py", f'KEY = "{tokens.aws_access_key_id()}"\n')
        in_repo.commit("add settings")
        in_repo.write("notes.md", "plain\n<!-- TODO: finish -->\n")
        return in_repo

    def test_staged_by_default(self, worked: GitRepo) -> None:
        assert invoke("check") == (EXIT_OK, "preflight: nothing to check, no staged changes.\n")

    def test_unstaged(self, worked: GitRepo) -> None:
        code, output = invoke("check", "--unstaged")
        assert code == EXIT_OK
        assert "PF006" in output
        assert "(unstaged changes)" in output

    def test_all(self, worked: GitRepo) -> None:
        worked.write("extra.md", "<!-- FIXME: later -->\n")
        worked.stage("extra.md")
        code, output = invoke("check", "--all")
        assert code == EXIT_OK
        assert "extra.md" in output
        assert "notes.md" in output
        assert "(staged and unstaged changes)" in output

    def test_branch(self, worked: GitRepo) -> None:
        code, output = invoke("check", "--branch", "main")
        assert code == EXIT_FINDINGS
        assert "PF001" in output
        assert "PF006" not in output
        assert "(changes since main)" in output

    def test_unknown_branch_is_an_error(self, worked: GitRepo) -> None:
        code, output = invoke("check", "--branch", "no-such-branch")
        assert code == EXIT_ERROR
        assert "preflight: error: cannot compare against 'no-such-branch'" in output

    @pytest.mark.parametrize(
        ("args", "names"),
        [
            (["--unstaged", "--all"], "--unstaged and --all"),
            (["--all", "--branch", "main"], "--all and --branch"),
            (["--unstaged", "--all", "--branch", "main"], "--unstaged and --all and --branch"),
        ],
    )
    def test_modes_cannot_be_combined(self, worked: GitRepo, args: list[str], names: str) -> None:
        code, output = invoke("check", *args)
        assert code == EXIT_ERROR
        assert f"preflight: error: {names} cannot be combined" in output


class TestQuiet:
    def test_prints_nothing_when_nothing_blocks(self, in_repo: GitRepo) -> None:
        stage_todo(in_repo)
        assert invoke("check", "--quiet") == (EXIT_OK, "")

    def test_shows_only_blocking_findings(self, in_repo: GitRepo) -> None:
        stage_todo(in_repo)
        stage_secret(in_repo)
        code, output = invoke("check", "-q")
        assert code == EXIT_FINDINGS
        assert "PF001" in output
        assert "PF006" not in output
        assert "PF010" not in output

    def test_strict_still_blocks_on_hidden_warnings(self, in_repo: GitRepo) -> None:
        stage_todo(in_repo)
        assert invoke("check", "--quiet", "--strict") == (EXIT_FINDINGS, "")


class TestJsonFormat:
    def test_report_is_valid_json_and_keeps_the_exit_code(self, in_repo: GitRepo) -> None:
        stage_secret(in_repo)
        code, output = invoke("check", "--format", "json")
        document = json.loads(output)
        assert code == EXIT_FINDINGS
        assert document["summary"]["blocking"] is True
        assert [finding["rule_id"] for finding in document["findings"]] == ["PF010", "PF001"]

    def test_clean_repository_still_prints_a_document(self, in_repo: GitRepo) -> None:
        code, output = invoke("check", "-f", "json")
        assert code == EXIT_OK
        assert json.loads(output)["findings"] == []

    def test_quiet_keeps_only_blocking_findings(self, in_repo: GitRepo) -> None:
        stage_secret(in_repo)
        document = json.loads(invoke("check", "--format", "json", "--quiet")[1])
        assert [finding["rule_id"] for finding in document["findings"]] == ["PF001"]

    def test_strict_is_reflected_in_the_document(self, in_repo: GitRepo) -> None:
        stage_todo(in_repo)
        code, output = invoke("check", "--format", "json", "--strict")
        assert code == EXIT_FINDINGS
        assert json.loads(output)["summary"]["blocking"] is True

    def test_unknown_format_is_a_usage_error(self, in_repo: GitRepo) -> None:
        assert invoke("check", "--format", "xml")[0] == EXIT_ERROR


class TestSarifFormat:
    def test_report_is_sarif_and_keeps_the_exit_code(self, in_repo: GitRepo) -> None:
        stage_secret(in_repo)
        code, output = invoke("check", "--format", "sarif")
        document = json.loads(output)
        assert code == EXIT_FINDINGS
        assert document["version"] == "2.1.0"
        results = document["runs"][0]["results"]
        assert [result["ruleId"] for result in results] == ["PF010", "PF001"]
        assert tokens.aws_access_key_id() not in output

    def test_clean_repository_has_an_empty_results_array(self, in_repo: GitRepo) -> None:
        code, output = invoke("check", "--format", "sarif")
        assert code == EXIT_OK
        assert json.loads(output)["runs"][0]["results"] == []


class TestOutputFile:
    def test_sarif_is_written_to_the_file_and_not_to_stdout(
        self, in_repo: GitRepo, tmp_path: Path
    ) -> None:
        stage_secret(in_repo)
        target = tmp_path / "preflight.sarif"
        code, output = invoke("check", "--format", "sarif", "--output", str(target))
        assert code == EXIT_FINDINGS
        assert output == ""
        assert json.loads(target.read_text(encoding="utf-8"))["version"] == "2.1.0"

    def test_file_is_utf8_with_lf_endings(self, in_repo: GitRepo, tmp_path: Path) -> None:
        in_repo.write("docs/café.md", "<!-- TODO: übersetzen -->\n")
        in_repo.stage()
        target = tmp_path / "report.txt"
        assert invoke("check", "-o", str(target))[0] == EXIT_OK
        data = target.read_bytes()
        assert b"\r" not in data
        assert data.endswith(b"(staged changes).\n")
        assert "docs/café.md" in data.decode("utf-8")
        assert "<!-- TODO: übersetzen -->" in data.decode("utf-8")

    def test_json_file_ends_with_a_newline(self, in_repo: GitRepo, tmp_path: Path) -> None:
        target = tmp_path / "report.json"
        invoke("check", "-f", "json", "-o", str(target))
        text = target.read_text(encoding="utf-8")
        assert text.endswith("}\n")
        assert json.loads(text)["findings"] == []

    def test_quiet_applies_to_the_file(self, in_repo: GitRepo, tmp_path: Path) -> None:
        stage_todo(in_repo)
        target = tmp_path / "report.json"
        invoke("check", "-f", "json", "-q", "-o", str(target))
        assert json.loads(target.read_text(encoding="utf-8"))["findings"] == []

    def test_unwritable_path_is_an_error(self, in_repo: GitRepo, tmp_path: Path) -> None:
        code, output = invoke("check", "-o", str(tmp_path / "missing-dir" / "report.txt"))
        assert code == EXIT_ERROR
        assert "preflight: error: cannot write" in output


class TestErrors:
    def test_outside_a_repository(
        self, tmp_path: Path, isolated_git_env: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        code, output = invoke("check")
        assert code == EXIT_ERROR
        assert "preflight: error: not inside a git repository" in output

    def test_invalid_config(self, in_repo: GitRepo) -> None:
        in_repo.write(".preflight.toml", 'disable = ["PF999"]\n')
        code, output = invoke("check")
        assert code == EXIT_ERROR
        assert "preflight: error:" in output
        assert "unknown rule ID 'PF999'" in output

    def test_missing_explicit_config(self, in_repo: GitRepo) -> None:
        code, output = invoke("check", "--config", "missing.toml")
        assert code == EXIT_ERROR
        assert "config file not found: missing.toml" in output

    def test_explicit_config_is_used(self, in_repo: GitRepo, tmp_path: Path) -> None:
        config = tmp_path / "relaxed.toml"
        config.write_text('disable = ["PF001", "PF010"]\n', encoding="utf-8")
        stage_secret(in_repo)
        assert invoke("check", "-c", str(config))[0] == EXIT_OK

    def test_unknown_option_is_a_usage_error(self, in_repo: GitRepo) -> None:
        assert invoke("check", "--no-such-option")[0] == EXIT_ERROR

    def test_unknown_command_is_a_usage_error(self, in_repo: GitRepo) -> None:
        code, output = invoke("frobnicate")
        assert code == EXIT_ERROR
        assert "frobnicate" in output


class TestTopLevel:
    def test_version(self) -> None:
        assert invoke("--version") == (EXIT_OK, f"git-preflight {__version__}\n")

    def test_help_lists_the_commands(self) -> None:
        code, output = invoke("--help")
        assert code == EXIT_OK
        assert "check" in plain_text(output)
        assert "without a command" in plain_text(output)


class TestDefaultCommand:
    def test_no_arguments_runs_check(self, in_repo: GitRepo) -> None:
        stage_secret(in_repo)
        assert invoke() == invoke("check")
        assert invoke()[0] == EXIT_FINDINGS

    def test_options_without_a_command_go_to_check(self, in_repo: GitRepo) -> None:
        stage_todo(in_repo)
        assert invoke("--strict")[0] == EXIT_FINDINGS
        assert invoke("-q") == (EXIT_OK, "")
        in_repo.write("notes.md", "<!-- TODO: finish -->\n<!-- FIXME: more -->\n")
        assert "(unstaged changes)" in invoke("--unstaged")[1]

    def test_option_values_are_passed_along(self, in_repo: GitRepo) -> None:
        in_repo.write("notes.md", "plain\n")
        in_repo.commit()
        assert invoke("--branch", "main") == invoke("check", "--branch", "main")

    def test_explicit_command_still_works(self, in_repo: GitRepo) -> None:
        assert invoke("check", "--help")[0] == EXIT_OK

    def test_help_for_the_group_is_not_redirected(self) -> None:
        output = plain_text(invoke("--help")[1])
        assert "Usage: preflight [OPTIONS] COMMAND" in output

    def test_help_reads_the_same_where_colour_is_forced(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The condition CI runs under, reproduced on any machine.

        Typer reads ``GITHUB_ACTIONS`` once, at import, into ``FORCE_TERMINAL``.
        Setting the variable here would be too late, so the test sets what
        it turns into.
        """
        monkeypatch.setattr(rich_utils, "FORCE_TERMINAL", True)
        output = invoke("--help")[1]
        assert "\x1b[" in output
        assert "Usage: preflight [OPTIONS] COMMAND" in plain_text(output)


class TestMain:
    def test_exit_code_reaches_the_process(
        self, in_repo: GitRepo, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stage_secret(in_repo)
        monkeypatch.setattr(sys, "argv", ["preflight", "check"])
        with pytest.raises(SystemExit) as exit_info:
            cli.main()
        assert exit_info.value.code == EXIT_FINDINGS

    def test_crash_exits_with_2_not_1(
        self,
        in_repo: GitRepo,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def explode(*args: object, **kwargs: object) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(cli, "run_check", explode)
        monkeypatch.setattr(sys, "argv", ["preflight", "check"])
        monkeypatch.delenv(cli.DEBUG_VARIABLE, raising=False)
        with pytest.raises(SystemExit) as exit_info:
            cli.main()
        assert exit_info.value.code == EXIT_ERROR
        stderr = capsys.readouterr().err
        assert "preflight: internal error: RuntimeError('boom')" in stderr
        assert "Traceback" not in stderr

    def test_crash_shows_a_traceback_in_debug_mode(
        self,
        in_repo: GitRepo,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def explode(*args: object, **kwargs: object) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(cli, "run_check", explode)
        monkeypatch.setattr(sys, "argv", ["preflight", "check"])
        monkeypatch.setenv(cli.DEBUG_VARIABLE, "1")
        with pytest.raises(SystemExit):
            cli.main()
        assert "Traceback" in capsys.readouterr().err

    def test_python_dash_m(self, in_repo: GitRepo) -> None:
        stage_secret(in_repo)
        result = subprocess.run(
            [sys.executable, "-m", "preflight", "check"],
            cwd=in_repo.root,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == EXIT_FINDINGS
        assert "PF001" in result.stdout
