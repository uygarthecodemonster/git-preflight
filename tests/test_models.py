"""Tests for the diff data model."""

from __future__ import annotations

import dataclasses

import pytest

from preflight.models import DiffFile, DiffHunk, DiffLine, FileStatus, LineType


def _line(line_type: LineType, content: str, old: int | None, new: int | None) -> DiffLine:
    return DiffLine(line_type=line_type, content=content, old_lineno=old, new_lineno=new)


def _hunk() -> DiffHunk:
    return DiffHunk(
        old_start=1,
        old_count=2,
        new_start=1,
        new_count=3,
        header="@@ -1,2 +1,3 @@ def main():",
        lines=(
            _line(LineType.CONTEXT, "a", 1, 1),
            _line(LineType.REMOVED, "b", 2, None),
            _line(LineType.ADDED, "c", None, 2),
            _line(LineType.ADDED, "d", None, 3),
        ),
    )


def test_models_are_frozen() -> None:
    line = _line(LineType.ADDED, "x", None, 1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        line.content = "y"  # type: ignore[misc]


def test_models_are_hashable() -> None:
    file = DiffFile(old_path="a.py", new_path="a.py", status=FileStatus.MODIFIED, hunks=(_hunk(),))
    assert hash(file) == hash(dataclasses.replace(file))


def test_enums_serialise_as_plain_strings() -> None:
    assert str(LineType.ADDED) == "added"
    assert str(FileStatus.RENAMED) == "renamed"


def test_hunk_added_lines_keeps_only_additions() -> None:
    assert [line.content for line in _hunk().added_lines] == ["c", "d"]


def test_file_added_lines_spans_all_hunks() -> None:
    file = DiffFile(
        old_path="a.py",
        new_path="a.py",
        status=FileStatus.MODIFIED,
        hunks=(_hunk(), _hunk()),
    )
    assert [line.content for line in file.added_lines] == ["c", "d", "c", "d"]
    assert file.added_count == 4
    assert file.removed_count == 2


def test_path_prefers_the_new_path() -> None:
    renamed = DiffFile(old_path="old.py", new_path="new.py", status=FileStatus.RENAMED)
    assert renamed.path == "new.py"


def test_path_falls_back_to_the_old_path_for_deleted_files() -> None:
    deleted = DiffFile(old_path="gone.py", new_path=None, status=FileStatus.DELETED)
    assert deleted.path == "gone.py"


def test_path_requires_at_least_one_side() -> None:
    broken = DiffFile(old_path=None, new_path=None, status=FileStatus.MODIFIED)
    with pytest.raises(ValueError, match="at least one"):
        _ = broken.path
