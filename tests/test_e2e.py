"""End-to-end tests: the real program, as a separate process, in real repositories.

The other CLI tests call the app in-process. These start ``python -m preflight``
the way a shell, a git hook or a CI job would, so they also cover argument
parsing, stream encoding and the exit code that reaches the caller.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests import tokens
from tests.conftest import GitRepo

PASS, BLOCKED, FAILED = 0, 1, 2


def preflight(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run the CLI in a child process and capture its output as UTF-8 text."""
    return subprocess.run(
        [sys.executable, "-m", "preflight", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def findings(cwd: Path, *args: str) -> list[tuple[str, int | None, str]]:
    """Run a check and return ``(path, line, rule_id)`` for every finding."""
    result = preflight(cwd, "check", "--format", "json", *args)
    assert result.returncode in (PASS, BLOCKED), result.stderr
    report = json.loads(result.stdout)
    return [(item["path"], item["line"], item["rule_id"]) for item in report["findings"]]


@pytest.fixture
def project(repo: GitRepo) -> GitRepo:
    """A small committed project on ``main``."""
    repo.write("README.md", "# Shop\n")
    repo.write("src/shop/cart.py", "".join(f"LINE_{n} = {n}\n" for n in range(1, 61)))
    repo.write("tests/test_cart.py", "def test_cart():\n    assert True\n")
    repo.commit("feat: add cart")
    return repo


class TestCommitWorkflow:
    def test_secret_is_blocked_then_passes_once_removed(self, project: GitRepo) -> None:
        project.write("src/shop/settings.py", f'AWS_KEY = "{tokens.aws_access_key_id()}"\n')
        project.write("tests/test_settings.py", "def test_settings():\n    assert True\n")
        project.stage()
        blocked = preflight(project.root, "check")
        assert blocked.returncode == BLOCKED
        assert "PF001" in blocked.stdout
        assert tokens.aws_access_key_id() not in blocked.stdout

        project.write("src/shop/settings.py", 'AWS_KEY = os.environ["AWS_KEY"]\n')
        project.stage()
        passed = preflight(project.root, "check")
        assert passed.returncode == PASS
        assert passed.stdout == "preflight: no problems in 2 changed files (staged changes).\n"

    def test_first_commit_of_a_new_repository(self, repo: GitRepo) -> None:
        repo.write("app.py", "import pdb; pdb.set_trace()\n")
        repo.stage()
        assert ("app.py", 1, "PF004") in findings(repo.root)

    def test_nothing_staged(self, project: GitRepo) -> None:
        result = preflight(project.root)
        assert result.returncode == PASS
        assert result.stdout == "preflight: nothing to check, no staged changes.\n"

    def test_runs_from_a_subdirectory(self, project: GitRepo) -> None:
        project.write("src/shop/debug.py", "breakpoint()\n")
        project.stage()
        assert ("src/shop/debug.py", 1, "PF004") in findings(project.root / "src" / "shop")

    def test_lockfile_hashes_do_not_drown_a_real_key(self, project: GitRepo) -> None:
        digest = tokens.pseudo_random(86, seed="lock")
        project.write(
            "package-lock.json",
            f'{{\n  "integrity": "sha512-{digest}==",\n  "resolved": "https://registry/x.tgz"\n}}\n',
        )
        project.write("deploy.sh", f"export GH_TOKEN={tokens.github_token()}\n")
        project.stage()
        assert findings(project.root) == [("deploy.sh", 1, "PF001")]


class TestOnlyAddedLinesAreJudged:
    def test_old_problems_in_a_touched_file_are_not_reported(self, repo: GitRepo) -> None:
        repo.write(
            "legacy.py",
            f'KEY = "{tokens.aws_access_key_id()}"\nbreakpoint()\n# TODO: clean up\nVALUE = 1\n',
        )
        repo.commit("chore: import legacy code")
        repo.write(
            "legacy.py",
            f'KEY = "{tokens.aws_access_key_id()}"\nbreakpoint()\n# TODO: clean up\nVALUE = 2\n',
        )
        repo.stage()
        result = preflight(repo.root, "check")
        assert result.returncode == PASS
        assert result.stdout == "preflight: no problems in 1 changed file (staged changes).\n"

    def test_deleting_a_file_full_of_problems_passes(self, repo: GitRepo) -> None:
        repo.write("legacy.py", f'KEY = "{tokens.aws_access_key_id()}"\nbreakpoint()\n')
        repo.commit("chore: import legacy code")
        repo.git("rm", "-q", "legacy.py")
        assert findings(repo.root) == []

    def test_line_numbers_across_several_hunks(self, project: GitRepo) -> None:
        lines = [f"LINE_{n} = {n}\n" for n in range(1, 61)]
        lines[4] = "breakpoint()\n"
        lines[49] = "import pdb; pdb.set_trace()\n"
        lines.insert(20, "EXTRA = 0\n")
        project.write("src/shop/cart.py", "".join(lines))
        project.stage()
        assert findings(project.root) == [
            ("src/shop/cart.py", 5, "PF004"),
            ("src/shop/cart.py", 51, "PF004"),
        ]

    def test_renamed_and_edited_file_is_reported_under_its_new_path(self, project: GitRepo) -> None:
        project.git("mv", "src/shop/cart.py", "src/shop/basket.py")
        content = (project.root / "src/shop/basket.py").read_text(encoding="utf-8")
        project.write("src/shop/basket.py", content.replace("LINE_30 = 30\n", "breakpoint()\n"))
        project.stage()
        assert findings(project.root) == [("src/shop/basket.py", 30, "PF004")]


class TestComparisonModes:
    @pytest.fixture
    def dirty(self, project: GitRepo) -> GitRepo:
        """A clean staged file and a debugger call that is not staged."""
        project.write("docs/guide.md", "# Guide\n")
        project.stage()
        project.write("src/shop/cart.py", "breakpoint()\n")
        return project

    def test_staged_is_the_default(self, dirty: GitRepo) -> None:
        assert preflight(dirty.root).returncode == PASS

    def test_unstaged(self, dirty: GitRepo) -> None:
        assert preflight(dirty.root, "--unstaged").returncode == BLOCKED
        assert findings(dirty.root, "--unstaged") == [("src/shop/cart.py", 1, "PF004")]

    def test_all_covers_both(self, dirty: GitRepo) -> None:
        result = preflight(dirty.root, "check", "--all", "--format", "json")
        assert result.returncode == BLOCKED
        assert json.loads(result.stdout)["summary"]["files_checked"] == 2

    def test_branch_checks_commits_and_ignores_the_working_tree(self, project: GitRepo) -> None:
        project.git("switch", "-q", "-c", "feature")
        project.write("src/shop/pay.py", f'STRIPE = "{tokens.stripe_key()}"\n')
        project.commit("feat: add payments")
        project.write("src/shop/cart.py", "breakpoint()\n")
        result = preflight(project.root, "--branch", "main")
        assert result.returncode == BLOCKED
        assert "changes since main" in result.stdout
        assert ("src/shop/pay.py", 1, "PF001") in findings(project.root, "--branch", "main")
        assert "cart.py" not in result.stdout

    def test_branch_skips_what_the_base_gained_meanwhile(self, project: GitRepo) -> None:
        project.git("switch", "-q", "-c", "feature")
        project.write("docs/guide.md", "# Guide\n")
        project.commit("docs: add guide")
        project.git("switch", "-q", "main")
        project.write("hotfix.py", "breakpoint()\n")
        project.commit("fix: hotfix")
        project.git("switch", "-q", "feature")
        assert findings(project.root, "--branch", "main") == []

    def test_modes_cannot_be_combined(self, project: GitRepo) -> None:
        result = preflight(project.root, "--all", "--unstaged")
        assert result.returncode == FAILED
        assert result.stdout == ""
        assert "cannot be combined" in result.stderr


class TestRealWorldFiles:
    def test_merge_conflict_markers_are_blocked(self, project: GitRepo) -> None:
        project.git("switch", "-q", "-c", "feature")
        project.write("README.md", "# Shop (feature)\n")
        project.commit("docs: rename on feature")
        project.git("switch", "-q", "main")
        project.write("README.md", "# Shop (main)\n")
        project.commit("docs: rename on main")
        project.git("merge", "feature", check=False)
        assert "<<<<<<<" in (project.root / "README.md").read_text(encoding="utf-8")
        project.stage()
        result = preflight(project.root)
        assert result.returncode == BLOCKED
        rules = {rule for _, _, rule in findings(project.root)}
        assert rules == {"PF009"}

    def test_path_with_spaces_and_non_ascii_characters(self, project: GitRepo) -> None:
        name = "docs/caf\u00e9 men\u00fc/my notes.py"
        project.write(name, "breakpoint()\n")
        project.stage()
        assert (name, 1, "PF004") in findings(project.root)
        terminal = preflight(project.root)
        assert terminal.returncode == BLOCKED
        assert "my notes.py" in terminal.stdout

    def test_crlf_file_keeps_line_numbers_and_clean_snippets(self, project: GitRepo) -> None:
        project.write("src/shop/win.py", b"import os\r\n\r\nbreakpoint()\r\n")
        project.write("tests/test_win.py", b"def test_win():\r\n    assert True\r\n")
        project.stage()
        result = preflight(project.root, "check", "--format", "json")
        (finding,) = json.loads(result.stdout)["findings"]
        assert (finding["line"], finding["rule_id"]) == (3, "PF004")
        assert finding["snippet"] == "breakpoint()"

    def test_file_without_a_trailing_newline(self, project: GitRepo) -> None:
        project.write("src/shop/cart.py", "LINE_1 = 1\nbreakpoint()")
        project.stage()
        assert findings(project.root) == [("src/shop/cart.py", 2, "PF004")]

    def test_large_binary_file(self, project: GitRepo) -> None:
        project.write("data/dump.bin", bytes(range(256)) * 2400)
        project.stage()
        result = preflight(project.root, "check", "--format", "json")
        assert result.returncode == BLOCKED
        by_rule = {item["rule_id"]: item for item in json.loads(result.stdout)["findings"]}
        assert set(by_rule) == {"PF007", "PF008"}
        assert by_rule["PF007"]["message"] == "File is 600 KB, over the 500 KB limit"

    def test_mode_change_alone_passes(self, project: GitRepo) -> None:
        project.git("update-index", "--chmod=+x", "src/shop/cart.py")
        assert findings(project.root) == []


class TestConfiguration:
    def test_pyproject_table_disables_a_rule(self, project: GitRepo) -> None:
        project.write("src/shop/cart.py", "breakpoint()\n")
        project.stage()
        assert preflight(project.root).returncode == BLOCKED
        project.write("pyproject.toml", '[tool.preflight]\ndisable = ["PF004"]\n')
        assert preflight(project.root).returncode == PASS

    def test_dotfile_wins_over_pyproject(self, project: GitRepo) -> None:
        project.write("src/shop/cart.py", "breakpoint()\n")
        project.stage()
        project.write("pyproject.toml", '[tool.preflight]\ndisable = ["PF004"]\n')
        project.write(".preflight.toml", "disable = []\n")
        assert preflight(project.root).returncode == BLOCKED

    def test_severity_override_makes_a_warning_block(self, project: GitRepo) -> None:
        project.write("src/shop/cart.py", "# TODO: rewrite\n")
        project.stage()
        assert preflight(project.root).returncode == PASS
        project.write(".preflight.toml", '[severity]\nPF006 = "error"\n')
        assert preflight(project.root).returncode == BLOCKED

    def test_severity_override_makes_an_error_advisory(self, project: GitRepo) -> None:
        project.write("src/shop/cart.py", "breakpoint()\n")
        project.stage()
        project.write(".preflight.toml", '[severity]\nPF004 = "info"\n')
        result = preflight(project.root, "--strict")
        assert result.returncode == PASS
        assert "PF004" in result.stdout

    def test_ignore_glob_skips_vendored_code(self, project: GitRepo) -> None:
        project.write("vendor/lib/tool.py", "breakpoint()\n")
        project.stage()
        project.write(".preflight.toml", 'ignore = ["vendor/"]\n')
        assert findings(project.root) == []

    def test_file_size_limit_is_configurable(self, project: GitRepo) -> None:
        project.write("docs/big.md", "word\n" * 600)
        project.stage()
        assert findings(project.root) == []
        project.write(".preflight.toml", "max_file_size_kb = 2\n")
        assert findings(project.root) == [("docs/big.md", None, "PF007")]

    def test_inline_suppression(self, project: GitRepo) -> None:
        project.write(
            "src/shop/cart.py",
            "breakpoint()  # preflight: ignore[PF004]\nbreakpoint()\n",
        )
        project.stage()
        assert findings(project.root) == [("src/shop/cart.py", 2, "PF004")]

    def test_explicit_config_file(self, project: GitRepo, tmp_path: Path) -> None:
        project.write("src/shop/cart.py", "breakpoint()\n")
        project.stage()
        config = tmp_path / "team.toml"
        config.write_text('disable = ["PF004"]\n', encoding="utf-8")
        assert preflight(project.root, "--config", str(config)).returncode == PASS


class TestFailures:
    def test_invalid_config_is_an_error_not_a_verdict(self, project: GitRepo) -> None:
        project.write(".preflight.toml", 'disable = ["PF999"]\n')
        result = preflight(project.root)
        assert result.returncode == FAILED
        assert result.stdout == ""
        assert "unknown rule ID 'PF999'" in result.stderr

    def test_malformed_toml(self, project: GitRepo) -> None:
        project.write(".preflight.toml", "ignore = [\n")
        result = preflight(project.root)
        assert result.returncode == FAILED
        assert "invalid TOML" in result.stderr

    def test_outside_a_repository(
        self, tmp_path: Path, isolated_git_env: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
        result = preflight(tmp_path)
        assert result.returncode == FAILED
        assert "not inside a git repository" in result.stderr

    def test_unknown_base_branch(self, project: GitRepo) -> None:
        result = preflight(project.root, "--branch", "no-such-branch")
        assert result.returncode == FAILED
        assert "no-such-branch" in result.stderr

    def test_unknown_option(self, project: GitRepo) -> None:
        assert preflight(project.root, "--nonsense").returncode == FAILED


class TestMachineOutput:
    @pytest.fixture
    def flagged(self, project: GitRepo) -> GitRepo:
        project.write("src/shop/cart.py", "breakpoint()\n# TODO: rewrite\n")
        project.stage()
        return project

    def test_json_agrees_with_the_exit_code(self, flagged: GitRepo) -> None:
        result = preflight(flagged.root, "--format", "json")
        report = json.loads(result.stdout)
        assert result.returncode == BLOCKED
        assert report["summary"] == {
            "files_checked": 1,
            "findings": 2,
            "errors": 1,
            "warnings": 1,
            "infos": 0,
            "blocking": True,
        }

    def test_json_on_stdout_is_not_mixed_with_anything_else(self, project: GitRepo) -> None:
        result = preflight(project.root, "--format", "json")
        assert result.stderr == ""
        assert json.loads(result.stdout)["findings"] == []

    def test_sarif_file_for_code_scanning(self, flagged: GitRepo, tmp_path: Path) -> None:
        target = tmp_path / "preflight.sarif"
        result = preflight(flagged.root, "--format", "sarif", "--output", str(target))
        assert result.returncode == BLOCKED
        assert result.stdout == ""
        sarif = json.loads(target.read_text(encoding="utf-8"))
        assert sarif["version"] == "2.1.0"
        (run,) = sarif["runs"]
        assert run["tool"]["driver"]["name"] == "git-preflight"
        locations = [
            (
                item["ruleId"],
                item["level"],
                item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
                item["locations"][0]["physicalLocation"]["region"]["startLine"],
            )
            for item in run["results"]
        ]
        assert locations == [
            ("PF004", "error", "src/shop/cart.py", 1),
            ("PF006", "warning", "src/shop/cart.py", 2),
        ]

    def test_quiet_prints_nothing_for_warnings(self, project: GitRepo) -> None:
        project.write("src/shop/cart.py", "# TODO: rewrite\n")
        project.stage()
        result = preflight(project.root, "--quiet")
        assert result.returncode == PASS
        assert result.stdout == ""

    def test_quiet_still_shows_what_blocks(self, flagged: GitRepo) -> None:
        result = preflight(flagged.root, "--quiet")
        assert result.returncode == BLOCKED
        assert "PF004" in result.stdout
        assert "PF006" not in result.stdout


class TestShipping:
    def test_pr_summary_for_a_feature_branch(self, project: GitRepo, tmp_path: Path) -> None:
        project.git("switch", "-q", "-c", "feature")
        project.write("src/shop/pay.py", "def pay(amount):\n    return amount\n")
        project.commit("feat: add payments")
        project.write(".github/workflows/ci.yml", "on: push\n")
        project.commit("ci: run on push")
        target = tmp_path / "PR_BODY.md"
        result = preflight(project.root, "pr-summary", "--out", str(target))
        assert result.returncode == PASS
        body = target.read_text(encoding="utf-8")
        assert "- feat: add payments\n- ci: run on push\n" in body
        assert "### Source (1)" in body
        assert "### CI/CD (1)" in body
        assert "- [ ] CI/CD configuration changed (`.github/workflows/ci.yml`)" in body
        assert "- [ ] Add tests for new files without a matching test: `src/shop/pay.py`." in body

    def test_init_then_commit_through_the_hook(self, project: GitRepo) -> None:
        assert preflight(project.root, "init", "--install-hook").returncode == PASS
        project.write("src/shop/cart.py", "breakpoint()\n")
        project.stage()
        blocked = subprocess.run(
            ["git", "commit", "-m", "wip"], cwd=project.root, capture_output=True, check=False
        )
        assert blocked.returncode != 0
        assert b"PF004" in blocked.stdout + blocked.stderr
        project.write("src/shop/cart.py", "LINE_1 = 1\n")
        project.stage()
        passed = subprocess.run(
            ["git", "commit", "-m", "fix"], cwd=project.root, capture_output=True, check=False
        )
        assert passed.returncode == 0, passed.stderr

    def test_version(self, tmp_path: Path) -> None:
        result = preflight(tmp_path, "--version")
        assert result.returncode == PASS
        assert result.stdout.startswith("git-preflight ")
