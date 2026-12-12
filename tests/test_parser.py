"""Unit tests for the unified diff parser."""

from __future__ import annotations

from preflight.models import FileStatus
from preflight.parser import parse_diff

MODIFIED = """\
diff --git a/src/app.py b/src/app.py
index 83db48f..bf2a1c9 100644
--- a/src/app.py
+++ b/src/app.py
@@ -1,3 +1,4 @@
 import os
+import sys

 def main():
"""


class TestFileHeaders:
    def test_empty_diff_has_no_files(self) -> None:
        assert parse_diff("") == []

    def test_whitespace_only_diff_has_no_files(self) -> None:
        assert parse_diff("\n\n") == []

    def test_modified_file_has_both_paths(self) -> None:
        (file,) = parse_diff(MODIFIED)
        assert file.old_path == "src/app.py"
        assert file.new_path == "src/app.py"
        assert file.status is FileStatus.MODIFIED

    def test_each_git_header_starts_a_new_file(self) -> None:
        second = MODIFIED.replace("src/app.py", "src/util.py")
        files = parse_diff(MODIFIED + second)
        assert [file.path for file in files] == ["src/app.py", "src/util.py"]

    def test_text_before_the_first_header_is_ignored(self) -> None:
        (file,) = parse_diff("warning: something from git\n" + MODIFIED)
        assert file.path == "src/app.py"

    def test_path_comes_from_the_git_header_when_no_patch_follows(self) -> None:
        (file,) = parse_diff("diff --git a/docs/notes.md b/docs/notes.md\n")
        assert file.old_path == "docs/notes.md"
        assert file.new_path == "docs/notes.md"

    def test_git_header_with_spaces_in_the_path_splits_in_the_middle(self) -> None:
        (file,) = parse_diff("diff --git a/my notes b/file.md b/my notes b/file.md\n")
        assert file.old_path == "my notes b/file.md"
        assert file.new_path == "my notes b/file.md"

    def test_git_header_with_different_paths_splits_on_the_new_prefix(self) -> None:
        (file,) = parse_diff("diff --git a/old.py b/new.py\n")
        assert file.old_path == "old.py"
        assert file.new_path == "new.py"

    def test_mnemonic_prefixes_are_stripped(self) -> None:
        diff = "diff --git i/app.py w/app.py\n--- i/app.py\n+++ w/app.py\n"
        (file,) = parse_diff(diff)
        assert file.old_path == "app.py"
        assert file.new_path == "app.py"
