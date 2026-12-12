"""Tests for the benchmark repository."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from benchmark.dataset import Case, Label
from benchmark.workspace import (
    WorkspaceError,
    case_directory,
    cases_for_paths,
    git_environment,
    materialise,
)
from preflight.git import DiffSource, read_diff
from preflight.models import FileStatus
from preflight.parser import parse_diff

CASES = [
    Case("new-file", Label.SECRET, "c", "config/settings.py", "n", "A = 1\nB = 2\n"),
    Case("changed", Label.BENIGN, "c", "app/db.py", "n", "x = 1\ny = 2\n", before="x = 1\n"),
    Case("lockfile", Label.BENIGN, "c", "package-lock.json", "n", "{}\n"),
]


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, env=git_environment(), capture_output=True, check=True
    )
    return result.stdout.decode("utf-8")


def test_case_directories_are_numbered_in_dataset_order() -> None:
    assert [case_directory(index) for index in (0, 9, 106)] == ["c001", "c010", "c107"]


def test_every_case_is_staged_under_its_own_directory(tmp_path: Path) -> None:
    directories = materialise(CASES, tmp_path)
    assert directories == {"c001": "new-file", "c002": "changed", "c003": "lockfile"}
    staged = git(tmp_path, "diff", "--cached", "--name-only").split()
    assert staged == ["c001/config/settings.py", "c002/app/db.py", "c003/package-lock.json"]


def test_nothing_is_left_unstaged(tmp_path: Path) -> None:
    materialise(CASES, tmp_path)
    assert git(tmp_path, "status", "--porcelain").splitlines() == [
        "A  c001/config/settings.py",
        "M  c002/app/db.py",
        "A  c003/package-lock.json",
    ]


def test_before_content_makes_the_case_a_modification(tmp_path: Path) -> None:
    materialise(CASES, tmp_path)
    files = {file.path: file for file in parse_diff(read_diff(tmp_path, DiffSource()))}
    changed = files["c002/app/db.py"]
    assert changed.status is FileStatus.MODIFIED
    assert [line.content for line in changed.added_lines] == ["y = 2"]
    assert files["c001/config/settings.py"].status is FileStatus.ADDED


def test_content_is_written_byte_for_byte(tmp_path: Path) -> None:
    materialise(CASES, tmp_path)
    assert (tmp_path / "c001/config/settings.py").read_bytes() == b"A = 1\nB = 2\n"


def test_dataset_without_modifications_still_gets_a_base_commit(tmp_path: Path) -> None:
    materialise(CASES[:1], tmp_path)
    assert git(tmp_path, "log", "--format=%s").strip() == "base"


def test_failure_to_set_up_is_reported(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the repository should be\n", encoding="utf-8")
    with pytest.raises(WorkspaceError, match="cannot set up"):
        materialise(CASES, blocker)


def test_git_environment_ignores_the_machine_configuration() -> None:
    environment = git_environment()
    assert environment["GIT_CONFIG_NOSYSTEM"] == "1"
    assert "GIT_CONFIG_GLOBAL" in environment
    assert "GIT_INDEX_FILE" not in environment


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["c001/config/settings.py"], {"new-file"}),
        (["c001\\config\\settings.py"], {"new-file"}),
        (["./c002/app/db.py", "c002/app/db.py"], {"changed"}),
        (["c001/a.py", "c003/package-lock.json"], {"new-file", "lockfile"}),
        (["README.md", "c999/x.py"], set()),
        ([], set()),
    ],
)
def test_paths_map_back_to_cases(paths: list[str], expected: set[str]) -> None:
    directories = {"c001": "new-file", "c002": "changed", "c003": "lockfile"}
    assert cases_for_paths(paths, directories) == expected
