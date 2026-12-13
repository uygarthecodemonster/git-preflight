"""Tests for the CredData reader, on a tiny stand-in built for each test.

No file of the real dataset is used or needed here.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmark.creddata import (
    HELD_OUT,
    TUNING,
    CredDataError,
    LabelledFile,
    Span,
    load_creddata,
    split_of,
)

HEADER = (
    "Id,FileID,Domain,RepoName,FilePath,LineStart,LineEnd,GroundTruth,"
    "ValueStart,ValueEnd,CryptographyKey,PredefinedPattern,Category"
)


def row(path: str, start: int, end: int, label: str, category: str = "Password") -> str:
    repo, name = path.split("/")[1], path.rsplit("/", 1)[1].split(".")[0]
    return f"1,{name},GitHub,{repo},{path},{start},{end},{label},,,,,{category}"


def write_dataset(root: Path, tables: dict[str, list[str]], files: dict[str, str]) -> Path:
    (root / "meta").mkdir(parents=True)
    (root / "data").mkdir()
    for repo, rows in tables.items():
        text = "\n".join([HEADER, *rows]) + "\n"
        (root / "meta" / f"{repo}.csv").write_text(text, encoding="utf-8", newline="\n")
    for path, content in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    return root


@pytest.fixture
def dataset(tmp_path: Path) -> Path:
    return write_dataset(
        tmp_path / "CredData",
        {
            "aaaa0001": [
                row("data/aaaa0001/src/f1.py", 3, 3, "T", "Password"),
                row("data/aaaa0001/src/f1.py", 3, 3, "T", "Token:Secret"),
                row("data/aaaa0001/src/f1.py", 9, 9, "F", "Key"),
                row("data/aaaa0001/test/f2.yml", 1, 4, "T", "PEM Private Key"),
                row("data/aaaa0001/_/f3.md", 2, 2, "X", "Password"),
            ],
            "bbbb0002": [
                row("data/bbbb0002/src/f4.go", 5, 5, "F", "Key"),
                row("data/bbbb0002/src/gone.go", 5, 5, "T", "Key"),
            ],
        },
        {
            "data/aaaa0001/src/f1.py": "a\nb\nc\n",
            "data/aaaa0001/test/f2.yml": "key\n",
            "data/aaaa0001/_/f3.md": "text\n",
            "data/aaaa0001/LICENSE": "MIT\n",
            "data/bbbb0002/src/f4.go": "package main\n",
        },
    )


class TestLoad:
    def test_files_in_path_order_with_their_labels(self, dataset: Path) -> None:
        loaded = load_creddata(dataset)
        assert [file.path for file in loaded.files] == [
            "data/aaaa0001/_/f3.md",
            "data/aaaa0001/src/f1.py",
            "data/aaaa0001/test/f2.yml",
            "data/bbbb0002/src/f4.go",
        ]
        assert [file.is_secret for file in loaded.files] == [False, True, True, False]
        assert [file.repo for file in loaded.files] == ["aaaa0001"] * 3 + ["bbbb0002"]

    def test_rows_on_the_same_lines_become_one_span(self, dataset: Path) -> None:
        source = load_creddata(dataset).files[1]
        assert source.secrets == (Span(3, 3, ("Password", "Secret", "Token")),)
        assert source.others == (Span(9, 9, ("Key",)),)
        assert source.id == "data/aaaa0001/src/f1.py"

    def test_multi_line_spans_are_kept(self, dataset: Path) -> None:
        key = load_creddata(dataset).files[2]
        assert key.secrets == (Span(1, 4, ("PEM Private Key",)),)

    def test_test_values_and_placeholders_are_not_secrets(self, dataset: Path) -> None:
        readme = load_creddata(dataset).files[0]
        assert readme.secrets == ()
        assert readme.others == (Span(2, 2, ("Password",)),)

    def test_file_sizes_are_recorded(self, dataset: Path) -> None:
        assert load_creddata(dataset).files[1].size == 6

    def test_files_missing_on_disk_are_counted_and_left_out(self, dataset: Path) -> None:
        loaded = load_creddata(dataset)
        assert loaded.missing_files == 1
        assert loaded.secret_spans == 2

    def test_files_without_labels_are_ignored(self, dataset: Path) -> None:
        assert all("LICENSE" not in file.path for file in load_creddata(dataset).files)

    def test_revision_comes_from_the_commit_marker(self, dataset: Path) -> None:
        assert load_creddata(dataset).revision is None
        (dataset / "COMMIT").write_text("0123abcd\n", encoding="utf-8")
        assert load_creddata(dataset).revision == "0123abcd"

    def test_fingerprint_follows_the_labels_only(self, dataset: Path) -> None:
        before = load_creddata(dataset).fingerprint
        assert len(before) == 12
        (dataset / "data/aaaa0001/src/f1.py").write_text("changed\n", encoding="utf-8")
        assert load_creddata(dataset).fingerprint == before
        table = dataset / "meta" / "bbbb0002.csv"
        table.write_bytes(table.read_bytes().replace(b"\n", b"\r\n"))
        assert load_creddata(dataset).fingerprint == before
        table.write_bytes(table.read_bytes().replace(b",F,", b",T,"))
        assert load_creddata(dataset).fingerprint != before


class TestErrors:
    def test_not_a_dataset_directory(self, tmp_path: Path) -> None:
        with pytest.raises(CredDataError, match="no meta/ and data/ directories"):
            load_creddata(tmp_path)

    def test_no_labels(self, tmp_path: Path) -> None:
        root = write_dataset(tmp_path / "d", {"aaaa0001": []}, {})
        with pytest.raises(CredDataError, match="no labelled lines"):
            load_creddata(root)

    @pytest.mark.parametrize(
        ("bad_row", "message"),
        [
            (row("data/aaaa0001/src/f1.py", 3, 3, "Y"), "aaaa0001.csv:2: unknown label 'Y'"),
            (row("data/aaaa0001/src/f1.py", 4, 3, "T"), "bad line range 4-3"),
            (row("data/aaaa0001/src/f1.py", 0, 3, "T"), "bad line range 0-3"),
            ("1,f1,GitHub,r,data/aaaa0001/src/f1.py,x,3,T,,,,,Key", "LineStart is not a number"),
            (row("data/../../etc/passwd", 1, 1, "T"), "unexpected file path"),
            (row("elsewhere/aaaa0001/f1.py", 1, 1, "T"), "unexpected file path"),
        ],
    )
    def test_bad_rows(self, tmp_path: Path, bad_row: str, message: str) -> None:
        root = write_dataset(tmp_path / "d", {"aaaa0001": [bad_row]}, {})
        with pytest.raises(CredDataError, match=message):
            load_creddata(root)

    def test_missing_column(self, tmp_path: Path) -> None:
        root = write_dataset(tmp_path / "d", {}, {})
        (root / "meta" / "x.csv").write_text("Id,FilePath\n1,data/a/b/c.py\n", encoding="utf-8")
        with pytest.raises(CredDataError, match=r"x\.csv: missing column LineStart"):
            load_creddata(root)


class TestSplit:
    def test_is_stable(self) -> None:
        assert split_of("02dfa7ec") == split_of("02dfa7ec")
        assert {split_of(f"{number:08x}") for number in range(200)} == {HELD_OUT, TUNING}

    def test_about_one_repository_in_five_is_held_out(self) -> None:
        held_out = sum(split_of(f"{number:08x}") == HELD_OUT for number in range(2000))
        assert 320 <= held_out <= 480

    def test_a_file_is_in_the_split_of_its_repository(self, dataset: Path) -> None:
        for file in load_creddata(dataset).files:
            assert file.split == split_of(file.repo)


def test_span_overlap() -> None:
    span = Span(5, 8)
    assert span.overlaps(8, 8)
    assert span.overlaps(1, 5)
    assert span.overlaps(6, 7)
    assert not span.overlaps(9, 12)
    assert not span.overlaps(1, 4)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("data/aaaa0001/test/f.py", True),
        ("data/aaaa0001/test/example/f.py", True),
        ("data/aaaa0001/src/f.py", False),
        ("data/aaaa0001/_/f.py", False),
        ("data/aaaa0001/docs/test.py", False),
        ("data/test/src/f.py", False),
    ],
)
def test_files_from_test_directories(path: str, expected: bool) -> None:
    assert LabelledFile(path=path, repo=path.split("/")[1], size=1).in_tests is expected


class TestOnly:
    def test_keeps_the_files_of_one_split(self, tmp_path: Path) -> None:
        root = write_dataset(
            tmp_path / "CredData",
            {
                "aaaa0001": [row("data/aaaa0001/src/a.py", 1, 1, "T", "Key")],
                "dddd0004": [row("data/dddd0004/src/d.py", 1, 1, "T", "Key")],
            },
            {"data/aaaa0001/src/a.py": "x\n", "data/dddd0004/src/d.py": "x\n"},
        )
        dataset = load_creddata(root)
        assert [file.repo for file in dataset.only(TUNING).files] == ["aaaa0001"]
        assert [file.repo for file in dataset.only(HELD_OUT).files] == ["dddd0004"]
        assert dataset.only(HELD_OUT).fingerprint == dataset.fingerprint

    def test_an_unknown_split_is_an_error(self, tmp_path: Path) -> None:
        root = write_dataset(
            tmp_path / "CredData",
            {"aaaa0001": [row("data/aaaa0001/src/a.py", 1, 1, "T", "Key")]},
            {"data/aaaa0001/src/a.py": "x\n"},
        )
        with pytest.raises(CredDataError, match="unknown split 'test'"):
            load_creddata(root).only("test")
