"""Tests for the pull request summary."""

from __future__ import annotations

from preflight.engine import run_rules
from preflight.git import DiffMode, DiffSource
from preflight.models import DiffFile
from preflight.parser import parse_diff
from preflight.runner import CheckResult
from preflight.summary import build_pr_summary

from .helpers import added_file, binary_file, modified_file

STAGED = DiffSource(DiffMode.STAGED)

DELETED = """\
diff --git a/src/old.py b/src/old.py
deleted file mode 100644
--- a/src/old.py
+++ /dev/null
@@ -1,2 +0,0 @@
-import os
-print(os.name)
"""

RENAMED = """\
diff --git a/src/before.py b/src/after.py
similarity index 100%
rename from src/before.py
rename to src/after.py
"""

MODE_CHANGE = """\
diff --git a/scripts/run.sh b/scripts/run.sh
old mode 100644
new mode 100755
"""


def summarize(*files: DiffFile, source: DiffSource = STAGED, commits: tuple[str, ...] = ()) -> str:
    result = CheckResult(source, files, tuple(run_rules(list(files))))
    return build_pr_summary(result, commits)


def section(text: str, title: str) -> str:
    """The body of one ``##`` section."""
    _, _, rest = text.partition(f"## {title}\n")
    assert rest, f"section {title!r} is missing"
    return rest.split("\n## ")[0]


def test_has_the_four_sections_in_order() -> None:
    text = summarize(added_file("src/app.py", ["x = 1"]))
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Summary of Changes",
        "## Files Modified by Category",
        "## Risk/Impact Checklist",
        "## Test Plan",
    ]


def test_ends_with_exactly_one_newline() -> None:
    text = summarize(added_file("src/app.py", ["x = 1"]))
    assert text.endswith("\n")
    assert not text.endswith("\n\n")


def test_is_deterministic() -> None:
    files = (added_file("src/app.py", ["x = 1"]), added_file("README.md", ["hello"]))
    assert summarize(*files) == summarize(*files)


class TestSummarySection:
    def test_counts_files_and_lines(self) -> None:
        text = summarize(
            added_file("src/app.py", ["x = 1", "y = 2"]),
            modified_file("src/util.py", removed=["a = 1"], added=["a = 2"]),
            *parse_diff(DELETED),
        )
        summary = section(text, "Summary of Changes")
        assert "- 3 files changed (1 added, 1 modified, 1 deleted), +3 -3 lines." in summary

    def test_uses_the_singular_for_one_file(self) -> None:
        summary = section(summarize(added_file("src/app.py", ["x = 1"])), "Summary of Changes")
        assert "- 1 file changed (1 added), +1 -0 lines." in summary

    def test_lists_areas_in_category_order(self) -> None:
        text = summarize(
            added_file("README.md", ["hello"]),
            added_file("tests/test_app.py", ["x = 1"]),
            added_file("src/app.py", ["x = 1"]),
            added_file("src/more.py", ["x = 1"]),
        )
        summary = section(text, "Summary of Changes")
        assert "- Areas touched: Source (2), Tests (1), Documentation (1)." in summary

    def test_says_what_was_compared(self) -> None:
        source = DiffSource(DiffMode.BRANCH, "main")
        text = summarize(added_file("src/app.py", ["x = 1"]), source=source)
        assert "- Compared: changes since main." in section(text, "Summary of Changes")

    def test_lists_commit_subjects_in_the_given_order(self) -> None:
        commits = ("feat: add login", "fix: handle empty password")
        text = summarize(added_file("src/app.py", ["x = 1"]), commits=commits)
        summary = section(text, "Summary of Changes")
        assert "Commits (2):\n\n- feat: add login\n- fix: handle empty password" in summary

    def test_leaves_out_commits_when_there_are_none(self) -> None:
        text = summarize(added_file("src/app.py", ["x = 1"]))
        assert "Commits" not in text

    def test_empty_change(self) -> None:
        text = summarize()
        assert "No changes found in the staged changes." in section(text, "Summary of Changes")
        assert section(text, "Files Modified by Category").strip() == "None."


class TestFilesSection:
    def test_groups_files_under_their_category(self) -> None:
        text = summarize(
            added_file("src/app.py", ["x = 1"]),
            added_file("docs/guide.md", ["hello", "world"]),
        )
        files = section(text, "Files Modified by Category")
        assert "### Source (1)\n\n- `src/app.py` (added, +1 -0)" in files
        assert "### Documentation (1)\n\n- `docs/guide.md` (added, +2 -0)" in files

    def test_leaves_out_empty_categories(self) -> None:
        files = section(
            summarize(added_file("src/app.py", ["x = 1"])), "Files Modified by Category"
        )
        assert "### Tests" not in files
        assert "### Other" not in files

    def test_shows_both_paths_of_a_rename(self) -> None:
        files = section(summarize(*parse_diff(RENAMED)), "Files Modified by Category")
        assert "- `src/before.py` -> `src/after.py` (renamed, no content change)" in files

    def test_marks_binary_files(self) -> None:
        files = section(summarize(binary_file("assets/logo.png")), "Files Modified by Category")
        assert "- `assets/logo.png` (added, binary)" in files

    def test_shows_a_mode_change(self) -> None:
        files = section(summarize(*parse_diff(MODE_CHANGE)), "Files Modified by Category")
        assert "- `scripts/run.sh` (modified, mode 100644 -> 100755)" in files

    def test_shows_a_deleted_file(self) -> None:
        files = section(summarize(*parse_diff(DELETED)), "Files Modified by Category")
        assert "- `src/old.py` (deleted, +0 -2)" in files


class TestRiskSection:
    def test_clean_docs_change_has_everything_ticked(self) -> None:
        risk = section(summarize(added_file("docs/guide.md", ["hello"])), "Risk/Impact Checklist")
        assert "- [x] preflight check reports no findings." in risk
        assert "- [x] No dependency, CI, configuration, migration, deletion" in risk
        assert "- [ ]" not in risk

    def test_blocking_findings_come_first_with_their_location(self) -> None:
        text = summarize(added_file("src/app.py", ["x = 1", "breakpoint()"]))
        risk = section(text, "Risk/Impact Checklist")
        first = risk.strip().splitlines()[0]
        assert first == "- [ ] Fix 1 blocking preflight finding: PF004 in `src/app.py:2`."

    def test_many_blocking_findings_are_capped(self) -> None:
        text = summarize(added_file("src/app.py", ["breakpoint()"] * 7))
        risk = section(text, "Risk/Impact Checklist")
        assert "Fix 7 blocking preflight findings:" in risk
        assert risk.count("PF004 in") == 5
        assert "and 2 more." in risk

    def test_warnings_are_counted_by_rule(self) -> None:
        text = summarize(
            added_file("docs/notes.md", ["hello"]),
            modified_file("src/app.py", added=["x = 1  # TODO: tidy", "# FIXME: later"]),
            modified_file("tests/test_app.py", added=["y = 2"]),
        )
        risk = section(text, "Risk/Impact Checklist")
        assert "- [ ] Review 2 preflight warnings (PF006 x2)." in risk

    def test_flags_dependency_changes(self) -> None:
        risk = section(
            summarize(modified_file("pyproject.toml", added=["x = 1"])), "Risk/Impact Checklist"
        )
        assert "- [ ] Dependency or build files changed (`pyproject.toml`): confirm" in risk

    def test_flags_ci_changes(self) -> None:
        text = summarize(modified_file(".github/workflows/ci.yml", added=["on: push"]))
        risk = section(text, "Risk/Impact Checklist")
        assert "- [ ] CI/CD configuration changed (`.github/workflows/ci.yml`)" in risk

    def test_flags_configuration_changes(self) -> None:
        text = summarize(modified_file("config/settings.yaml", added=["debug: false"]))
        assert "- [ ] Configuration changed (`config/settings.yaml`)" in text

    def test_flags_migrations(self) -> None:
        text = summarize(added_file("db/migrations/0002_add_users.sql", ["SELECT 1;"]))
        risk = section(text, "Risk/Impact Checklist")
        assert "- [ ] Database migrations included (`db/migrations/0002_add_users.sql`)" in risk

    def test_flags_deleted_and_renamed_files_by_their_old_path(self) -> None:
        text = summarize(*parse_diff(DELETED), *parse_diff(RENAMED))
        risk = section(text, "Risk/Impact Checklist")
        assert "- [ ] Files deleted or renamed (`src/old.py`, `src/before.py`)" in risk

    def test_flags_new_binary_files(self) -> None:
        risk = section(summarize(binary_file("assets/logo.png")), "Risk/Impact Checklist")
        assert "- [ ] Binary files added (`assets/logo.png`)" in risk

    def test_flags_permission_changes(self) -> None:
        risk = section(summarize(*parse_diff(MODE_CHANGE)), "Risk/Impact Checklist")
        assert "- [ ] File permissions changed (`scripts/run.sh`)" in risk

    def test_flags_large_changes(self) -> None:
        text = summarize(added_file("docs/big.md", [f"line {n}" for n in range(501)]))
        risk = section(text, "Risk/Impact Checklist")
        assert "- [ ] Large change (+501 -0 lines): consider splitting it for review." in risk

    def test_does_not_flag_a_change_at_the_size_limit(self) -> None:
        text = summarize(added_file("docs/big.md", [f"line {n}" for n in range(500)]))
        assert "Large change" not in text

    def test_long_path_lists_are_capped(self) -> None:
        files = [modified_file(f"config/app{n}.yaml", added=["a: 1"]) for n in range(7)]
        risk = section(summarize(*files), "Risk/Impact Checklist")
        assert "`config/app4.yaml` and 2 more)" in risk
        assert "config/app5.yaml" not in risk


class TestTestPlanSection:
    def test_names_the_tests_in_the_change(self) -> None:
        text = summarize(
            modified_file("src/app.py", added=["x = 1"]),
            modified_file("tests/test_app.py", added=["y = 2"]),
        )
        plan = section(text, "Test Plan")
        assert "- [ ] Run the tests added or changed here: `tests/test_app.py`." in plan
        assert "- [ ] Run the full test suite." in plan
        assert "No test files changed" not in plan

    def test_asks_for_tests_for_new_code_without_any(self) -> None:
        plan = section(summarize(added_file("src/billing.py", ["x = 1"])), "Test Plan")
        assert "- [ ] Add tests for new files without a matching test: `src/billing.py`." in plan
        assert "- [ ] No test files changed: add tests, or note which existing tests" in plan

    def test_deleted_tests_are_not_listed_as_tests_to_run(self) -> None:
        deleted = DELETED.replace("src/old.py", "tests/test_old.py")
        plan = section(summarize(*parse_diff(deleted)), "Test Plan")
        assert "Run the tests added or changed here" not in plan

    def test_dependency_change_asks_for_a_clean_install(self) -> None:
        plan = section(summarize(modified_file("pyproject.toml", added=["x = 1"])), "Test Plan")
        assert "- [ ] Run the full test suite." in plan
        assert "- [ ] Install dependencies from scratch in a clean environment." in plan

    def test_docs_change_asks_to_check_rendering(self) -> None:
        plan = section(summarize(added_file("docs/guide.md", ["hello"])), "Test Plan")
        assert plan.strip() == "- [ ] Check that the changed documentation renders correctly."

    def test_falls_back_to_a_generic_item(self) -> None:
        plan = section(summarize(binary_file("assets/logo.png")), "Test Plan")
        assert plan.strip() == "- [ ] Describe how this change was verified."
