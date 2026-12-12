"""Tests for the file-level rules."""

from __future__ import annotations

import pytest

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.parser import parse_diff
from preflight.rules import Rule, RuleContext
from preflight.rules.files import BinaryArtifactRule, LargeFileRule, format_size
from tests.helpers import added_file, binary_file, modified_file

LIMIT = 1024


def _run(rule: Rule, file: DiffFile, sizes: dict[str, int] | None = None) -> list[Finding]:
    context = RuleContext(files=(file,), max_file_size=LIMIT, file_sizes=sizes or {})
    return list(rule.check_file(file, context))


class TestLargeFileRule:
    def test_file_over_the_limit_is_blocked(self) -> None:
        file = modified_file("data/dump.sql", added=["x"])
        (finding,) = _run(LargeFileRule(), file, {"data/dump.sql": 3 * 1024 * 1024})
        assert finding.rule_id == "PF007"
        assert finding.severity is Severity.ERROR
        assert finding.line is None
        assert finding.snippet is None
        assert finding.message == "File is 3.0 MB, over the 1 KB limit"

    def test_file_at_the_limit_is_allowed(self) -> None:
        file = modified_file("data/dump.sql", added=["x"])
        assert _run(LargeFileRule(), file, {"data/dump.sql": LIMIT}) == []
        assert len(_run(LargeFileRule(), file, {"data/dump.sql": LIMIT + 1})) == 1

    def test_binary_file_uses_the_size_from_git(self) -> None:
        assert len(_run(LargeFileRule(), binary_file("video.mp4"), {"video.mp4": 5000})) == 1

    def test_binary_file_without_a_known_size_is_not_guessed(self) -> None:
        assert _run(LargeFileRule(), binary_file("video.mp4")) == []

    def test_new_text_file_falls_back_to_its_added_lines(self) -> None:
        big = added_file("big.txt", ["x" * 99] * 11)
        small = added_file("small.txt", ["x" * 99] * 10)
        assert len(_run(LargeFileRule(), big)) == 1
        assert _run(LargeFileRule(), small) == []

    def test_fallback_counts_utf8_bytes_and_the_missing_final_newline(self) -> None:
        diff = (
            "diff --git a/a.txt b/a.txt\nnew file mode 100644\n--- /dev/null\n+++ b/a.txt\n"
            "@@ -0,0 +1 @@\n+" + "é" * 512 + "\n\\ No newline at end of file\n"
        )
        (exact,) = parse_diff(diff)
        assert _run(LargeFileRule(), exact) == []
        (over,) = parse_diff(diff.replace("é" * 512, "é" * 512 + "x"))
        assert len(_run(LargeFileRule(), over)) == 1

    def test_modified_file_without_a_known_size_is_not_guessed(self) -> None:
        file = modified_file("big.txt", added=["x" * 5000])
        assert _run(LargeFileRule(), file) == []

    def test_deleted_file_is_ignored(self) -> None:
        diff = (
            "diff --git a/old.bin b/old.bin\ndeleted file mode 100644\n"
            "Binary files a/old.bin and /dev/null differ\n"
        )
        (file,) = parse_diff(diff)
        assert _run(LargeFileRule(), file, {"old.bin": 10**9}) == []

    def test_renamed_file_is_ignored(self) -> None:
        diff = (
            "diff --git a/old.bin b/new.bin\nsimilarity index 100%\n"
            "rename from old.bin\nrename to new.bin\n"
        )
        (file,) = parse_diff(diff)
        assert _run(LargeFileRule(), file, {"new.bin": 10**9}) == []


@pytest.mark.parametrize(
    ("size", "text"),
    [
        (0, "0 B"),
        (1023, "1023 B"),
        (1024, "1 KB"),
        (512_000, "500 KB"),
        (1024 * 1024 - 1, "1024 KB"),
        (1024 * 1024, "1.0 MB"),
        (1_572_864, "1.5 MB"),
    ],
)
def test_format_size(size: int, text: str) -> None:
    assert format_size(size) == text


class TestBinaryArtifactRule:
    @pytest.mark.parametrize(
        ("path", "message"),
        [
            ("build/app.exe", "Unexpected binary '.exe' file added"),
            ("lib/native.so", "Unexpected binary '.so' file added"),
            ("target/app.jar", "Unexpected binary '.jar' file added"),
            ("pkg/__pycache__/mod.cpython-312.pyc", "Unexpected binary '.pyc' file added"),
            ("release.ZIP", "Unexpected binary '.zip' file added"),
            ("data/cache.sqlite", "Unexpected binary '.sqlite' file added"),
            ("bin/tool", "Unexpected binary file without an extension added"),
            (".DS_Store", "Unexpected binary file without an extension added"),
        ],
    )
    def test_unexpected_binary_is_reported(self, path: str, message: str) -> None:
        (finding,) = _run(BinaryArtifactRule(), binary_file(path))
        assert finding.rule_id == "PF008"
        assert finding.severity is Severity.WARNING
        assert finding.line is None
        assert finding.message == message

    @pytest.mark.parametrize(
        "path",
        ["docs/logo.png", "static/Photo.JPG", "fonts/inter.woff2", "docs/spec.pdf", "a/b/c.ico"],
    )
    def test_recognised_assets_are_allowed(self, path: str) -> None:
        assert _run(BinaryArtifactRule(), binary_file(path)) == []

    def test_text_files_are_never_artifacts(self) -> None:
        assert _run(BinaryArtifactRule(), added_file("build/app.exe", ["not really"])) == []

    def test_modified_binary_is_not_new(self) -> None:
        diff = "diff --git a/app.exe b/app.exe\nBinary files a/app.exe and b/app.exe differ\n"
        (file,) = parse_diff(diff)
        assert _run(BinaryArtifactRule(), file) == []
