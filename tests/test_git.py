"""Tests for the git command wrapper."""

from __future__ import annotations

from pathlib import Path

import pytest

from preflight.git import (
    DiffMode,
    DiffSource,
    GitError,
    commit_subjects,
    default_base,
    file_sizes,
    has_commits,
    hooks_dir,
    read_diff,
    repo_root,
    run_git,
)
from preflight.parser import parse_diff
from tests.conftest import GitRepo


class TestRunGit:
    def test_returns_stdout(self, repo: GitRepo) -> None:
        assert run_git(["rev-parse", "--is-inside-work-tree"], repo.root).strip() == "true"

    def test_failure_raises_with_the_message_from_git(self, repo: GitRepo) -> None:
        with pytest.raises(GitError, match="Needed a single revision"):
            run_git(["rev-parse", "--verify", "unknown-ref"], repo.root)

    def test_failure_without_stderr_names_the_command(self, repo: GitRepo) -> None:
        with pytest.raises(GitError, match="git rev-parse exited with status 1"):
            run_git(["rev-parse", "--verify", "--quiet", "unknown-ref"], repo.root)

    def test_stdin_is_passed_through(self, repo: GitRepo) -> None:
        digest = run_git(["hash-object", "--stdin"], repo.root, stdin="hello\n").strip()
        assert digest == "ce013625030ba8dba906f756967f9e9ca394464a"

    def test_output_keeps_carriage_returns(self, repo: GitRepo) -> None:
        repo.write("win.txt", b"one\r\ntwo\r\n")
        repo.stage()
        assert "+one\r\n" in run_git(["diff", "--cached"], repo.root)

    def test_non_utf8_output_does_not_fail(self, repo: GitRepo) -> None:
        repo.write("latin.txt", b"caf\xe9\n")
        repo.stage()
        assert "+caf\ufffd\n" in run_git(["diff", "--cached"], repo.root)

    def test_missing_git_executable(self, repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PATH", "")
        with pytest.raises(GitError, match="git executable not found"):
            run_git(["status"], repo.root)

    def test_missing_working_directory(self, tmp_path: Path) -> None:
        with pytest.raises(GitError, match="git"):
            run_git(["status"], tmp_path / "does-not-exist")


class TestRepoRoot:
    def test_from_the_top_level(self, repo: GitRepo) -> None:
        assert repo_root(repo.root).resolve() == repo.root.resolve()

    def test_from_a_subdirectory(self, repo: GitRepo) -> None:
        nested = repo.root / "src" / "pkg"
        nested.mkdir(parents=True)
        assert repo_root(nested).resolve() == repo.root.resolve()

    def test_outside_a_repository(self, tmp_path: Path, isolated_git_env: None) -> None:
        with pytest.raises(GitError, match="not inside a git repository"):
            repo_root(tmp_path)


class TestHooksDir:
    def test_default_location(self, repo: GitRepo) -> None:
        assert hooks_dir(repo.root).resolve() == (repo.root / ".git" / "hooks").resolve()

    def test_relative_hooks_path_setting(self, repo: GitRepo) -> None:
        repo.git("config", "core.hooksPath", ".githooks")
        assert hooks_dir(repo.root).resolve() == (repo.root / ".githooks").resolve()

    def test_absolute_hooks_path_setting(self, repo: GitRepo, tmp_path: Path) -> None:
        shared = tmp_path / "shared-hooks"
        repo.git("config", "core.hooksPath", shared.as_posix())
        assert hooks_dir(repo.root).resolve() == shared.resolve()

    def test_linked_worktree_uses_the_hooks_of_the_main_repository(
        self, repo: GitRepo, tmp_path: Path
    ) -> None:
        repo.commit("initial")
        linked = tmp_path / "linked"
        repo.git("worktree", "add", "-q", str(linked))
        assert hooks_dir(linked).resolve() == (repo.root / ".git" / "hooks").resolve()


def _paths(repo: GitRepo, source: DiffSource) -> list[str]:
    return [file.path for file in parse_diff(read_diff(repo.root, source))]


@pytest.fixture
def worked_repo(repo: GitRepo) -> GitRepo:
    """One commit, then one staged file and one unstaged edit."""
    repo.write("committed.txt", "v1\n")
    repo.commit("initial")
    repo.write("staged.txt", "new\n")
    repo.stage("staged.txt")
    repo.write("committed.txt", "v2\n")
    return repo


class TestReadDiff:
    def test_staged_is_the_default(self, worked_repo: GitRepo) -> None:
        assert DiffSource() == DiffSource(DiffMode.STAGED)
        assert _paths(worked_repo, DiffSource()) == ["staged.txt"]

    def test_unstaged(self, worked_repo: GitRepo) -> None:
        assert _paths(worked_repo, DiffSource(DiffMode.UNSTAGED)) == ["committed.txt"]

    def test_all_combines_staged_and_unstaged(self, worked_repo: GitRepo) -> None:
        assert _paths(worked_repo, DiffSource(DiffMode.ALL)) == ["committed.txt", "staged.txt"]

    def test_all_works_before_the_first_commit(self, repo: GitRepo) -> None:
        assert not has_commits(repo.root)
        repo.write("first.txt", "hello\n")
        repo.stage()
        repo.write("first.txt", "hello\nworld\n")
        (file,) = parse_diff(read_diff(repo.root, DiffSource(DiffMode.ALL)))
        assert [line.content for line in file.added_lines] == ["hello", "world"]

    def test_staged_works_before_the_first_commit(self, repo: GitRepo) -> None:
        repo.write("first.txt", "hello\n")
        repo.stage()
        assert _paths(repo, DiffSource()) == ["first.txt"]

    def test_branch_compares_with_the_merge_base(self, worked_repo: GitRepo) -> None:
        repo = worked_repo
        repo.git("stash", "-u", "-q")
        repo.git("checkout", "-q", "-b", "feature")
        repo.write("feature.txt", "feature\n")
        repo.commit("feature work")
        repo.git("checkout", "-q", "main")
        repo.write("main-only.txt", "main\n")
        repo.commit("main moves on")
        repo.git("checkout", "-q", "feature")
        assert _paths(repo, DiffSource(DiffMode.BRANCH, "main")) == ["feature.txt"]

    def test_branch_ignores_uncommitted_changes(self, worked_repo: GitRepo) -> None:
        worked_repo.git("checkout", "-q", "-b", "feature")
        assert _paths(worked_repo, DiffSource(DiffMode.BRANCH, "main")) == []

    def test_unknown_base_is_reported_with_its_name(self, worked_repo: GitRepo) -> None:
        with pytest.raises(GitError, match="cannot compare against 'no-such-branch'"):
            read_diff(worked_repo.root, DiffSource(DiffMode.BRANCH, "no-such-branch"))

    def test_branch_mode_needs_a_base(self, worked_repo: GitRepo) -> None:
        with pytest.raises(GitError, match="needs a base ref"):
            read_diff(worked_repo.root, DiffSource(DiffMode.BRANCH))

    def test_renames_are_detected_even_when_disabled_in_config(self, repo: GitRepo) -> None:
        repo.write("old.txt", "".join(f"line {number}\n" for number in range(20)))
        repo.commit()
        repo.git("config", "diff.renames", "false")
        repo.git("mv", "old.txt", "new.txt")
        (file,) = parse_diff(read_diff(repo.root, DiffSource()))
        assert (file.old_path, file.new_path) == ("old.txt", "new.txt")

    def test_user_diff_settings_do_not_change_the_output(self, repo: GitRepo) -> None:
        repo.write("a.txt", "one\n")
        repo.commit()
        repo.write("a.txt", "two\n")
        repo.stage()
        plain = read_diff(repo.root, DiffSource())
        repo.git("config", "diff.noprefix", "true")
        repo.git("config", "diff.mnemonicPrefix", "true")
        repo.git("config", "color.diff", "always")
        repo.git("config", "diff.external", "false")
        assert read_diff(repo.root, DiffSource()) == plain


@pytest.mark.parametrize(
    ("source", "description"),
    [
        (DiffSource(), "staged changes"),
        (DiffSource(DiffMode.UNSTAGED), "unstaged changes"),
        (DiffSource(DiffMode.ALL), "staged and unstaged changes"),
        (DiffSource(DiffMode.BRANCH, "origin/main"), "changes since origin/main"),
    ],
)
def test_source_description(source: DiffSource, description: str) -> None:
    assert source.description == description


class TestFileSizes:
    def test_staged_sizes_come_from_the_index(self, repo: GitRepo) -> None:
        repo.write("data.bin", b"\x00" * 2048)
        repo.write("my docs/café.txt", "hello\n")
        repo.stage()
        repo.write("data.bin", b"\x00" * 10)
        sizes = file_sizes(repo.root, ["data.bin", "my docs/café.txt"], DiffSource())
        assert sizes == {"data.bin": 2048, "my docs/café.txt": 6}

    @pytest.mark.parametrize("mode", [DiffMode.UNSTAGED, DiffMode.ALL])
    def test_working_tree_sizes(self, repo: GitRepo, mode: DiffMode) -> None:
        repo.write("data.bin", b"\x00" * 2048)
        repo.stage()
        repo.write("data.bin", b"\x00" * 10)
        assert file_sizes(repo.root, ["data.bin"], DiffSource(mode)) == {"data.bin": 10}

    def test_branch_sizes_come_from_head(self, repo: GitRepo) -> None:
        repo.write("data.bin", b"\x00" * 2048)
        repo.commit()
        repo.write("data.bin", b"\x00" * 10)
        repo.stage()
        source = DiffSource(DiffMode.BRANCH, "main")
        assert file_sizes(repo.root, ["data.bin"], source) == {"data.bin": 2048}

    @pytest.mark.parametrize("mode", list(DiffMode))
    def test_unknown_paths_are_left_out(self, repo: GitRepo, mode: DiffMode) -> None:
        repo.write("known.txt", "x\n")
        repo.commit()
        sizes = file_sizes(repo.root, ["missing.txt", "known.txt"], DiffSource(mode, "main"))
        assert sizes == {"known.txt": 2}

    def test_no_paths_needs_no_git_call(self, tmp_path: Path) -> None:
        assert file_sizes(tmp_path / "not-a-repo", [], DiffSource()) == {}

    def test_path_with_a_newline_is_skipped(self, repo: GitRepo) -> None:
        repo.write("ok.txt", "x\n")
        repo.stage()
        assert file_sizes(repo.root, ["bad\nname.txt", "ok.txt"], DiffSource()) == {"ok.txt": 2}


class TestDefaultBase:
    def test_no_commits_means_no_base(self, repo: GitRepo) -> None:
        assert default_base(repo.root) is None

    def test_local_main(self, repo: GitRepo) -> None:
        repo.commit("initial")
        assert default_base(repo.root) == "main"

    def test_local_master(self, repo: GitRepo) -> None:
        repo.git("checkout", "-q", "-b", "master")
        repo.commit("initial")
        repo.git("checkout", "-q", "-b", "feature")
        assert default_base(repo.root) == "master"

    def test_remote_tracking_branch_wins_over_the_local_one(self, repo: GitRepo) -> None:
        repo.commit("initial")
        repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        assert default_base(repo.root) == "origin/main"

    def test_remote_default_branch_wins_over_the_usual_names(self, repo: GitRepo) -> None:
        repo.commit("initial")
        repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        repo.git("update-ref", "refs/remotes/origin/develop", "HEAD")
        repo.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
        assert default_base(repo.root) == "origin/develop"

    def test_unusual_branch_names_are_not_guessed(self, repo: GitRepo) -> None:
        repo.git("checkout", "-q", "-b", "trunk")
        repo.commit("initial")
        assert default_base(repo.root) is None


class TestCommitSubjects:
    def test_commits_since_the_base_oldest_first(self, repo: GitRepo) -> None:
        repo.commit("initial")
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("feat: first step")
        repo.commit("fix: second step with ünïcode")
        assert commit_subjects(repo.root, "main") == [
            "feat: first step",
            "fix: second step with ünïcode",
        ]

    def test_merge_commits_are_left_out(self, repo: GitRepo) -> None:
        repo.commit("initial")
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("feat: on feature")
        repo.git("checkout", "-q", "main")
        repo.commit("chore: on main")
        repo.git("checkout", "-q", "feature")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge main into feature", "main")
        assert commit_subjects(repo.root, "main") == ["feat: on feature"]

    def test_no_new_commits(self, repo: GitRepo) -> None:
        repo.commit("initial")
        assert commit_subjects(repo.root, "main") == []

    def test_unknown_base(self, repo: GitRepo) -> None:
        repo.commit("initial")
        with pytest.raises(GitError, match="cannot list commits since 'nope'"):
            commit_subjects(repo.root, "nope")
