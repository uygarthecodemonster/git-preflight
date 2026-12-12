"""Parser tests against diffs produced by the real git binary.

Hand-written fixtures encode what we believe git prints. These tests check
that belief on whatever git version and platform the suite runs on.
"""

from __future__ import annotations

from preflight.models import DiffFile, FileStatus
from preflight.parser import parse_diff
from tests.conftest import GitRepo

APP_V1 = "".join(f"line {number}\n" for number in range(1, 31))
APP_V2 = APP_V1.replace("line 3\n", "line three\nline 3b\n").replace("line 27\n", "")


def _staged(repo: GitRepo) -> dict[str, DiffFile]:
    repo.stage()
    return {file.path: file for file in parse_diff(repo.git("diff", "--cached", "-M"))}


def test_multi_hunk_edit_matches_the_new_file(repo: GitRepo) -> None:
    repo.write("app.txt", APP_V1)
    repo.commit()
    repo.write("app.txt", APP_V2)

    file = _staged(repo)["app.txt"]

    assert file.status is FileStatus.MODIFIED
    assert len(file.hunks) == 2
    new_lines = APP_V2.splitlines()
    for hunk in file.hunks:
        for line in hunk.lines:
            if line.new_lineno is not None:
                assert new_lines[line.new_lineno - 1] == line.content
    assert [(line.new_lineno, line.content) for line in file.added_lines] == [
        (3, "line three"),
        (4, "line 3b"),
    ]


def test_added_deleted_and_empty_files(repo: GitRepo) -> None:
    repo.write("gone.py", "x = 1\n")
    repo.commit()
    (repo.root / "gone.py").unlink()
    repo.write("new.py", "a = 1\nb = 2")
    repo.write("pkg/__init__.py", "")

    files = _staged(repo)

    assert files["gone.py"].status is FileStatus.DELETED
    assert files["gone.py"].new_path is None
    new = files["new.py"]
    assert new.status is FileStatus.ADDED
    assert new.old_path is None
    assert [line.no_newline_at_eof for line in new.added_lines] == [False, True]
    assert files["pkg/__init__.py"].status is FileStatus.ADDED
    assert files["pkg/__init__.py"].hunks == ()


def test_rename_of_a_path_with_spaces(repo: GitRepo) -> None:
    repo.write("my docs/old name.txt", APP_V1)
    repo.commit()
    (repo.root / "my docs" / "old name.txt").rename(repo.root / "my docs" / "new name.txt")

    (file,) = _staged(repo).values()

    assert file.status is FileStatus.RENAMED
    assert (file.old_path, file.new_path) == ("my docs/old name.txt", "my docs/new name.txt")


def test_edit_of_a_path_with_spaces(repo: GitRepo) -> None:
    repo.write("my docs/read me.txt", "hello\n")
    repo.commit()
    repo.write("my docs/read me.txt", "hello\nworld\n")

    (file,) = _staged(repo).values()

    assert (file.old_path, file.new_path) == ("my docs/read me.txt", "my docs/read me.txt")
    assert [line.content for line in file.added_lines] == ["world"]


def test_non_ascii_path_is_decoded(repo: GitRepo) -> None:
    repo.write("docs/café menü.md", "# Menu\n")

    (file,) = _staged(repo).values()

    assert file.new_path == "docs/café menü.md"


def test_binary_file_is_flagged(repo: GitRepo) -> None:
    repo.write("logo.bin", bytes(range(256)) * 4)

    (file,) = _staged(repo).values()

    assert file.is_binary
    assert file.status is FileStatus.ADDED
    assert file.hunks == ()


def test_binary_patch_format_is_skipped(repo: GitRepo) -> None:
    repo.write("logo.bin", bytes(range(256)) * 4)
    repo.write("after.txt", "text\n")
    repo.stage()

    files = parse_diff(repo.git("diff", "--cached", "--binary"))

    assert [(file.path, file.is_binary) for file in files] == [
        ("after.txt", False),
        ("logo.bin", True),
    ]


def test_mode_only_change(repo: GitRepo) -> None:
    repo.write("run.sh", "#!/bin/sh\n")
    repo.commit()
    repo.git("update-index", "--chmod=+x", "run.sh")

    (file,) = parse_diff(repo.git("diff", "--cached"))

    assert file.status is FileStatus.MODIFIED
    assert (file.old_mode, file.new_mode) == ("100644", "100755")
    assert file.hunks == ()


def test_crlf_file_content(repo: GitRepo) -> None:
    repo.write("win.bat", b"@echo off\r\npause\r\n")
    repo.commit()
    repo.write("win.bat", b"@echo off\r\necho hi\r\npause\r\n")

    (file,) = _staged(repo).values()

    assert [(line.new_lineno, line.content) for line in file.added_lines] == [(2, "echo hi")]


def test_unmerged_path_is_skipped(repo: GitRepo) -> None:
    repo.write("app.txt", "base\n")
    repo.commit()
    repo.git("checkout", "-q", "-b", "feature")
    repo.write("app.txt", "feature\n")
    repo.commit()
    repo.git("checkout", "-q", "main")
    repo.write("app.txt", "main\n")
    repo.commit()
    repo.git("merge", "feature", check=False)

    assert parse_diff(repo.git("diff")) == []
