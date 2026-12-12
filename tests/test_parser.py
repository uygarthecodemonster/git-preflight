"""Unit tests for the unified diff parser."""

from __future__ import annotations

import pytest

from preflight.models import FileStatus, LineType
from preflight.parser import DiffParseError, parse_diff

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


class TestHunkHeaders:
    def test_ranges_are_parsed(self) -> None:
        (file,) = parse_diff(MODIFIED)
        (hunk,) = file.hunks
        assert (hunk.old_start, hunk.old_count) == (1, 3)
        assert (hunk.new_start, hunk.new_count) == (1, 4)

    def test_header_keeps_the_raw_line_with_its_section(self) -> None:
        diff = MODIFIED.replace("@@ -1,3 +1,4 @@", "@@ -1,3 +1,4 @@ def main():")
        (file,) = parse_diff(diff)
        assert file.hunks[0].header == "@@ -1,3 +1,4 @@ def main():"

    def test_omitted_counts_default_to_one(self) -> None:
        diff = "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-old\n+new\n"
        (file,) = parse_diff(diff)
        (hunk,) = file.hunks
        assert (hunk.old_start, hunk.old_count) == (1, 1)
        assert (hunk.new_start, hunk.new_count) == (1, 1)

    def test_zero_counts_are_kept(self) -> None:
        diff = "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -0,0 +1,2 @@\n+a\n+b\n"
        (file,) = parse_diff(diff)
        (hunk,) = file.hunks
        assert (hunk.old_start, hunk.old_count) == (0, 0)
        assert (hunk.new_start, hunk.new_count) == (1, 2)

    def test_every_hunk_header_starts_a_hunk(self) -> None:
        diff = MODIFIED + "@@ -40,2 +41,3 @@ def helper():\n     return 1\n+\n \n"
        (file,) = parse_diff(diff)
        assert [hunk.new_start for hunk in file.hunks] == [1, 41]

    @pytest.mark.parametrize(
        "header",
        [
            "@@ -1,3 +1,4",
            "@@ -1,3 @@",
            "@@ -a,3 +1,4 @@",
            "@@ -1,x +1,4 @@",
            "@@ -1,3 +,4 @@",
        ],
    )
    def test_malformed_headers_are_rejected(self, header: str) -> None:
        diff = f"diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n{header}\n"
        with pytest.raises(DiffParseError, match="malformed hunk"):
            parse_diff(diff)


MULTI_HUNK = """\
diff --git a/calc.py b/calc.py
index 1111111..2222222 100644
--- a/calc.py
+++ b/calc.py
@@ -2,5 +2,6 @@ import math
 
 
 def area(radius):
-    return 3.14 * radius * radius
+    pi = math.pi
+    return pi * radius * radius
 
@@ -20,4 +21,3 @@ def volume(radius):
     return area(radius) * height
 
-# old helper
 def perimeter(radius):
"""


def _numbering(diff: str) -> list[tuple[str, int | None, int | None]]:
    (file,) = parse_diff(diff)
    return [
        (str(line.line_type), line.old_lineno, line.new_lineno)
        for hunk in file.hunks
        for line in hunk.lines
    ]


class TestHunkBodies:
    def test_line_types_and_content(self) -> None:
        (file,) = parse_diff(MODIFIED)
        lines = file.hunks[0].lines
        assert [line.line_type for line in lines] == [
            LineType.CONTEXT,
            LineType.ADDED,
            LineType.CONTEXT,
            LineType.CONTEXT,
        ]
        assert [line.content for line in lines] == ["import os", "import sys", "", "def main():"]

    def test_line_numbers_follow_both_sides(self) -> None:
        assert _numbering(MODIFIED) == [
            ("context", 1, 1),
            ("added", None, 2),
            ("context", 2, 3),
            ("context", 3, 4),
        ]

    def test_line_numbers_restart_from_each_hunk_header(self) -> None:
        assert _numbering(MULTI_HUNK) == [
            ("context", 2, 2),
            ("context", 3, 3),
            ("context", 4, 4),
            ("removed", 5, None),
            ("added", None, 5),
            ("added", None, 6),
            ("context", 6, 7),
            ("context", 20, 21),
            ("context", 21, 22),
            ("removed", 22, None),
            ("context", 23, 23),
        ]

    def test_added_lines_report_new_line_numbers(self) -> None:
        (file,) = parse_diff(MULTI_HUNK)
        assert [(line.new_lineno, line.content) for line in file.added_lines] == [
            (5, "    pi = math.pi"),
            (6, "    return pi * radius * radius"),
        ]

    def test_content_that_looks_like_a_file_header_stays_content(self) -> None:
        diff = (
            "diff --git a/notes.sql b/notes.sql\n"
            "--- a/notes.sql\n"
            "+++ b/notes.sql\n"
            "@@ -1,2 +1,2 @@\n"
            "--- a/old comment\n"
            "+++ b/new comment\n"
            " select 1;\n"
        )
        (file,) = parse_diff(diff)
        assert file.path == "notes.sql"
        assert [(str(line.line_type), line.content) for line in file.hunks[0].lines] == [
            ("removed", "-- a/old comment"),
            ("added", "++ b/new comment"),
            ("context", "select 1;"),
        ]

    def test_content_that_looks_like_a_git_header_stays_content(self) -> None:
        diff = (
            "diff --git a/README.md b/README.md\n"
            "--- a/README.md\n"
            "+++ b/README.md\n"
            "@@ -1 +1,2 @@\n"
            " Example:\n"
            "+diff --git a/x b/x\n"
        )
        (file,) = parse_diff(diff)
        assert [line.content for line in file.added_lines] == ["diff --git a/x b/x"]

    def test_blank_context_line_with_stripped_marker_is_context(self) -> None:
        header = "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n"
        diff = header + "@@ -1,3 +1,4 @@\n one\n\n+new\n two\n"
        assert _numbering(diff) == [
            ("context", 1, 1),
            ("context", 2, 2),
            ("added", None, 3),
            ("context", 3, 4),
        ]

    def test_truncated_hunk_keeps_the_lines_it_has(self) -> None:
        truncated = MODIFIED.rsplit("\n", 3)[0] + "\n" + MODIFIED.replace("app.py", "b.py")
        first, second = parse_diff(truncated)
        assert len(first.hunks[0].lines) == 2
        assert second.path == "src/b.py"
        assert len(second.hunks[0].lines) == 4

    def test_next_file_starts_after_a_complete_hunk(self) -> None:
        files = parse_diff(MULTI_HUNK + MODIFIED)
        assert [(file.path, len(file.hunks)) for file in files] == [
            ("calc.py", 2),
            ("src/app.py", 1),
        ]


ADDED = """\
diff --git a/src/new_module.py b/src/new_module.py
new file mode 100644
index 0000000..3b18e51
--- /dev/null
+++ b/src/new_module.py
@@ -0,0 +1,2 @@
+def hello():
+    return "hello"
"""

DELETED = """\
diff --git a/src/legacy.py b/src/legacy.py
deleted file mode 100644
index 3b18e51..0000000
--- a/src/legacy.py
+++ /dev/null
@@ -1,2 +0,0 @@
-def hello():
-    return "hello"
"""

EMPTY_FILE_HEADER = "diff --git a/pkg/__init__.py b/pkg/__init__.py\n"


class TestAddedAndDeletedFiles:
    def test_added_file_has_no_old_path(self) -> None:
        (file,) = parse_diff(ADDED)
        assert file.status is FileStatus.ADDED
        assert file.old_path is None
        assert file.new_path == "src/new_module.py"
        assert [line.new_lineno for line in file.added_lines] == [1, 2]

    def test_deleted_file_has_no_new_path(self) -> None:
        (file,) = parse_diff(DELETED)
        assert file.status is FileStatus.DELETED
        assert file.old_path == "src/legacy.py"
        assert file.new_path is None
        assert file.path == "src/legacy.py"
        assert [line.old_lineno for line in file.hunks[0].lines] == [1, 2]
        assert list(file.added_lines) == []

    def test_added_empty_file_has_no_patch(self) -> None:
        diff = EMPTY_FILE_HEADER + "new file mode 100644\nindex 0000000..e69de29\n"
        (file,) = parse_diff(diff)
        assert file.status is FileStatus.ADDED
        assert (file.old_path, file.new_path) == (None, "pkg/__init__.py")
        assert file.hunks == ()

    def test_deleted_empty_file_has_no_patch(self) -> None:
        diff = EMPTY_FILE_HEADER + "deleted file mode 100644\nindex e69de29..0000000\n"
        (file,) = parse_diff(diff)
        assert file.status is FileStatus.DELETED
        assert (file.old_path, file.new_path) == ("pkg/__init__.py", None)

    def test_dev_null_alone_marks_an_added_file(self) -> None:
        diff = ADDED.replace("new file mode 100644\n", "")
        (file,) = parse_diff(diff)
        assert file.status is FileStatus.ADDED

    def test_dev_null_alone_marks_a_deleted_file(self) -> None:
        diff = DELETED.replace("deleted file mode 100644\n", "")
        (file,) = parse_diff(diff)
        assert file.status is FileStatus.DELETED


PURE_RENAME = """\
diff --git a/src/old_name.py b/src/new_name.py
similarity index 100%
rename from src/old_name.py
rename to src/new_name.py
"""

RENAME_WITH_EDIT = """\
diff --git a/lib/util.py b/lib/helpers.py
similarity index 87%
rename from lib/util.py
rename to lib/helpers.py
index 4f2c1aa..9d0e3bb 100644
--- a/lib/util.py
+++ b/lib/helpers.py
@@ -1,3 +1,3 @@
 def slugify(text):
-    return text.lower()
+    return text.strip().lower()
 
"""


class TestRenamedFiles:
    def test_pure_rename_has_both_paths_and_no_hunks(self) -> None:
        (file,) = parse_diff(PURE_RENAME)
        assert file.status is FileStatus.RENAMED
        assert (file.old_path, file.new_path) == ("src/old_name.py", "src/new_name.py")
        assert file.hunks == ()

    def test_rename_with_edit_keeps_its_hunks(self) -> None:
        (file,) = parse_diff(RENAME_WITH_EDIT)
        assert file.status is FileStatus.RENAMED
        assert (file.old_path, file.new_path) == ("lib/util.py", "lib/helpers.py")
        assert [line.content for line in file.added_lines] == ["    return text.strip().lower()"]

    def test_rename_paths_with_spaces_come_from_the_rename_lines(self) -> None:
        diff = (
            "diff --git a/my docs/a b.txt b/my docs/c d.txt\n"
            "similarity index 100%\n"
            "rename from my docs/a b.txt\n"
            "rename to my docs/c d.txt\n"
        )
        (file,) = parse_diff(diff)
        assert (file.old_path, file.new_path) == ("my docs/a b.txt", "my docs/c d.txt")

    def test_copy_is_reported_as_an_added_file(self) -> None:
        diff = (
            "diff --git a/template.py b/service.py\n"
            "similarity index 100%\n"
            "copy from template.py\n"
            "copy to service.py\n"
        )
        (file,) = parse_diff(diff)
        assert file.status is FileStatus.ADDED
        assert (file.old_path, file.new_path) == (None, "service.py")


BINARY_ADDED = """\
diff --git a/assets/logo.png b/assets/logo.png
new file mode 100644
index 0000000..8a1b2c3
Binary files /dev/null and b/assets/logo.png differ
"""

BINARY_MODIFIED = """\
diff --git a/assets/logo.png b/assets/logo.png
index 8a1b2c3..9d4e5f6 100644
Binary files a/assets/logo.png and b/assets/logo.png differ
"""

BINARY_PATCH = """\
diff --git a/data/blob.bin b/data/blob.bin
new file mode 100644
index 0000000000000000000000000000000000000000..2e65efe2a145dda7ee51d1741299f848e5bf752e
GIT binary patch
literal 12
Tc${NkU|;|M00aO5

literal 0
Hc$@<O00001

"""


class TestBinaryFiles:
    def test_added_binary_file(self) -> None:
        (file,) = parse_diff(BINARY_ADDED)
        assert file.is_binary
        assert file.status is FileStatus.ADDED
        assert (file.old_path, file.new_path) == (None, "assets/logo.png")
        assert file.hunks == ()

    def test_modified_binary_file(self) -> None:
        (file,) = parse_diff(BINARY_MODIFIED)
        assert file.is_binary
        assert file.status is FileStatus.MODIFIED

    def test_text_files_are_not_binary(self) -> None:
        (file,) = parse_diff(MODIFIED)
        assert not file.is_binary

    def test_binary_patch_payload_is_skipped(self) -> None:
        text_file = MODIFIED
        binary, text = parse_diff(BINARY_PATCH + text_file)
        assert binary.is_binary
        assert binary.status is FileStatus.ADDED
        assert binary.hunks == ()
        assert text.path == "src/app.py"
        assert len(text.hunks) == 1

    def test_payload_that_looks_like_a_header_is_ignored(self) -> None:
        tricky = BINARY_PATCH.replace("Tc${NkU|;|M00aO5", "--- a/not-a-header")
        (file,) = parse_diff(tricky)
        assert file.path == "data/blob.bin"


MODE_ONLY = """\
diff --git a/scripts/deploy.sh b/scripts/deploy.sh
old mode 100644
new mode 100755
"""

MODE_WITH_EDIT = """\
diff --git a/scripts/deploy.sh b/scripts/deploy.sh
old mode 100644
new mode 100755
index 5e1c309..a0423d6
--- a/scripts/deploy.sh
+++ b/scripts/deploy.sh
@@ -1 +1,2 @@
 #!/bin/sh
+set -eu
"""


class TestModeChanges:
    def test_mode_only_change_is_a_modified_file_without_hunks(self) -> None:
        (file,) = parse_diff(MODE_ONLY)
        assert file.status is FileStatus.MODIFIED
        assert file.path == "scripts/deploy.sh"
        assert (file.old_mode, file.new_mode) == ("100644", "100755")
        assert file.hunks == ()

    def test_mode_change_with_edit_keeps_both(self) -> None:
        (file,) = parse_diff(MODE_WITH_EDIT)
        assert (file.old_mode, file.new_mode) == ("100644", "100755")
        assert [line.content for line in file.added_lines] == ["set -eu"]

    def test_unchanged_mode_comes_from_the_index_line(self) -> None:
        (file,) = parse_diff(MODIFIED)
        assert (file.old_mode, file.new_mode) == ("100644", "100644")

    def test_added_file_has_only_a_new_mode(self) -> None:
        (file,) = parse_diff(ADDED)
        assert (file.old_mode, file.new_mode) == (None, "100644")

    def test_deleted_file_has_only_an_old_mode(self) -> None:
        (file,) = parse_diff(DELETED)
        assert (file.old_mode, file.new_mode) == ("100644", None)

    def test_mode_is_unknown_without_any_mode_line(self) -> None:
        (file,) = parse_diff(PURE_RENAME)
        assert (file.old_mode, file.new_mode) == (None, None)


NO_NEWLINE_BOTH_SIDES = """\
diff --git a/VERSION b/VERSION
index 1111111..2222222 100644
--- a/VERSION
+++ b/VERSION
@@ -1 +1 @@
-1.0.0
\\ No newline at end of file
+1.0.1
\\ No newline at end of file
"""

NO_NEWLINE_FIXED = """\
diff --git a/VERSION b/VERSION
index 1111111..2222222 100644
--- a/VERSION
+++ b/VERSION
@@ -1 +1,2 @@
-1.0.0
\\ No newline at end of file
+1.0.1
+stable
"""


class TestNoNewlineAtEndOfFile:
    def test_marker_is_not_a_content_line(self) -> None:
        (file,) = parse_diff(NO_NEWLINE_BOTH_SIDES)
        assert [(str(line.line_type), line.content) for line in file.hunks[0].lines] == [
            ("removed", "1.0.0"),
            ("added", "1.0.1"),
        ]

    def test_marker_flags_the_line_before_it(self) -> None:
        (file,) = parse_diff(NO_NEWLINE_BOTH_SIDES)
        assert [line.no_newline_at_eof for line in file.hunks[0].lines] == [True, True]

    def test_marker_does_not_shift_line_numbers(self) -> None:
        (file,) = parse_diff(NO_NEWLINE_FIXED)
        removed, first, second = file.hunks[0].lines
        assert removed.no_newline_at_eof
        assert (first.new_lineno, first.no_newline_at_eof) == (1, False)
        assert (second.new_lineno, second.no_newline_at_eof) == (2, False)

    def test_marker_after_the_last_line_does_not_end_the_file(self) -> None:
        first, second = parse_diff(NO_NEWLINE_BOTH_SIDES + MODIFIED)
        assert first.hunks[0].lines[-1].no_newline_at_eof
        assert second.path == "src/app.py"

    def test_marker_between_hunks_belongs_to_the_earlier_hunk(self) -> None:
        diff = NO_NEWLINE_BOTH_SIDES + "@@ -9 +9 @@\n-x\n+y\n"
        (file,) = parse_diff(diff)
        first, second = file.hunks
        assert first.lines[-1].no_newline_at_eof
        assert not any(line.no_newline_at_eof for line in second.lines)


QUOTED_NON_ASCII = """\
diff --git "a/docs/caf\\303\\251 men\\303\\274.md" "b/docs/caf\\303\\251 men\\303\\274.md"
index 1111111..2222222 100644
--- "a/docs/caf\\303\\251 men\\303\\274.md"
+++ "b/docs/caf\\303\\251 men\\303\\274.md"
@@ -1 +1,2 @@
 # Menu
+Espresso
"""

SPACES_UNQUOTED = """\
diff --git a/my docs/read me.txt b/my docs/read me.txt
index 1111111..2222222 100644
--- a/my docs/read me.txt\t
+++ b/my docs/read me.txt\t
@@ -1 +1,2 @@
 hello
+world
"""


class TestQuotedPaths:
    def test_octal_escapes_decode_as_utf8(self) -> None:
        (file,) = parse_diff(QUOTED_NON_ASCII)
        assert file.old_path == "docs/café menü.md"
        assert file.new_path == "docs/café menü.md"
        assert [line.content for line in file.added_lines] == ["Espresso"]

    def test_quoted_git_header_is_enough_without_a_patch(self) -> None:
        header = QUOTED_NON_ASCII.splitlines()[0] + "\nold mode 100644\nnew mode 100755\n"
        (file,) = parse_diff(header)
        assert file.path == "docs/café menü.md"

    def test_unquoted_path_with_spaces_drops_the_trailing_tab(self) -> None:
        (file,) = parse_diff(SPACES_UNQUOTED)
        assert file.old_path == "my docs/read me.txt"
        assert file.new_path == "my docs/read me.txt"

    def test_quoted_path_with_spaces_drops_the_trailing_tab(self) -> None:
        diff = QUOTED_NON_ASCII.replace('.md"\n', '.md"\t\n')
        (file,) = parse_diff(diff)
        assert file.old_path == "docs/café menü.md"
        assert file.new_path == "docs/café menü.md"

    def test_timestamp_after_the_path_is_dropped(self) -> None:
        diff = SPACES_UNQUOTED.replace("txt\t\n", "txt\t2026-01-01 10:00:00 +0000\n")
        (file,) = parse_diff(diff)
        assert file.new_path == "my docs/read me.txt"

    def test_escaped_quote_backslash_and_tab(self) -> None:
        diff = 'diff --git "a/we\\\\ird \\"name\\"\\t.txt" "b/we\\\\ird \\"name\\"\\t.txt"\n'
        (file,) = parse_diff(diff)
        assert file.path == 'we\\ird "name"\t.txt'

    def test_quoted_rename_lines(self) -> None:
        diff = (
            'diff --git "a/\\346\\227\\247.txt" "b/\\346\\226\\260.txt"\n'
            "similarity index 100%\n"
            'rename from "\\346\\227\\247.txt"\n'
            'rename to "\\346\\226\\260.txt"\n'
        )
        (file,) = parse_diff(diff)
        assert file.status is FileStatus.RENAMED
        assert (file.old_path, file.new_path) == ("旧.txt", "新.txt")

    def test_only_the_new_side_quoted(self) -> None:
        (file,) = parse_diff('diff --git a/plain name.txt "b/caf\\303\\251.txt"\n')
        assert (file.old_path, file.new_path) == ("plain name.txt", "café.txt")

    def test_only_the_old_side_quoted(self) -> None:
        (file,) = parse_diff('diff --git "a/caf\\303\\251.txt" b/plain name.txt\n')
        assert (file.old_path, file.new_path) == ("café.txt", "plain name.txt")

    def test_unknown_escape_is_kept_literally(self) -> None:
        (file,) = parse_diff('diff --git "a/odd\\q.txt" "b/odd\\q.txt"\n')
        assert file.path == "odd\\q.txt"

    def test_invalid_utf8_is_replaced_instead_of_failing(self) -> None:
        (file,) = parse_diff('diff --git "a/bad\\377.txt" "b/bad\\377.txt"\n')
        assert file.path == "bad\ufffd.txt"

    def test_unterminated_quote_does_not_fail(self) -> None:
        (file,) = parse_diff('diff --git "a/broken\n')
        assert file.path == '"a/broken'


class TestLineEndings:
    def test_crlf_file_content_loses_its_carriage_return(self) -> None:
        diff = (
            "diff --git a/win.bat b/win.bat\n"
            "--- a/win.bat\n"
            "+++ b/win.bat\n"
            "@@ -1,2 +1,3 @@\n"
            " @echo off\r\n"
            "+echo hello\r\n"
            " pause\r\n"
        )
        (file,) = parse_diff(diff)
        assert [line.content for line in file.hunks[0].lines] == [
            "@echo off",
            "echo hello",
            "pause",
        ]

    def test_diff_converted_to_crlf_parses_like_the_original(self) -> None:
        for fixture in (MODIFIED, MULTI_HUNK, ADDED, DELETED, RENAME_WITH_EDIT, BINARY_ADDED):
            assert parse_diff(fixture.replace("\n", "\r\n")) == parse_diff(fixture)

    def test_no_newline_marker_survives_crlf(self) -> None:
        (file,) = parse_diff(NO_NEWLINE_BOTH_SIDES.replace("\n", "\r\n"))
        assert [line.no_newline_at_eof for line in file.hunks[0].lines] == [True, True]

    def test_carriage_return_inside_a_line_is_kept(self) -> None:
        diff = "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -0,0 +1 @@\n+one\rtwo\n"
        (file,) = parse_diff(diff)
        assert [line.content for line in file.added_lines] == ["one\rtwo"]

    @pytest.mark.parametrize("separator", ["\x0b", "\x0c", "\x1c", "\x85", "\u2028", "\u2029"])
    def test_unicode_line_separators_do_not_split_a_line(self, separator: str) -> None:
        diff = (
            "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n"
            f"@@ -0,0 +1,2 @@\n+left{separator}right\n+next\n"
        )
        (file,) = parse_diff(diff)
        assert [(line.new_lineno, line.content) for line in file.added_lines] == [
            (1, f"left{separator}right"),
            (2, "next"),
        ]

    def test_missing_final_newline_in_the_diff_itself(self) -> None:
        assert parse_diff(MODIFIED.rstrip("\n")) == parse_diff(MODIFIED)


COMBINED = """\
diff --cc src/app.py
index 1111111,2222222..0000000
--- a/src/app.py
+++ b/src/app.py
@@@ -1,3 -1,3 +1,7 @@@
  import os
++<<<<<<< HEAD
 +import sys
++=======
+ import json
++>>>>>>> feature
"""


class TestCombinedDiffs:
    def test_combined_diff_is_skipped(self) -> None:
        assert parse_diff(COMBINED) == []

    def test_files_around_a_combined_diff_are_kept(self) -> None:
        files = parse_diff(MODIFIED + COMBINED + ADDED)
        assert [file.path for file in files] == ["src/app.py", "src/new_module.py"]
        assert len(files[0].hunks[0].lines) == 4

    def test_combined_diff_after_a_truncated_hunk(self) -> None:
        truncated = MODIFIED.rsplit("\n", 2)[0] + "\n"
        (file,) = parse_diff(truncated + COMBINED)
        assert file.path == "src/app.py"
        assert len(file.hunks[0].lines) == 3
