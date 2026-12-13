"""Reads Samsung's CredData, a dataset of labelled lines from public repositories.

CredData (https://github.com/Samsung/CredData) is not part of this
repository and must never be. Its files come from real projects and its
labelled credentials are leaks, replaced by look-alikes of the same shape
when the dataset is generated. This module only reads a copy that someone
downloaded elsewhere:

    <root>/meta/<repo>.csv            one row per labelled line
    <root>/data/<repo>/<scope>/<id>.<ext>

Only labels and positions are loaded. File content is never read here.
"""

from __future__ import annotations

import csv
import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

TRUE_LABEL = "T"
# "F" is a false positive of some scanner, "X" a test value or a placeholder.
# CredData's own benchmark counts both as "not a credential".
_LABELS = frozenset({TRUE_LABEL, "F", "X"})
_COLUMNS = ("FilePath", "LineStart", "LineEnd", "GroundTruth", "Category")
HELD_OUT = "held-out"
TUNING = "tuning"
SPLITS = (TUNING, HELD_OUT)


class CredDataError(RuntimeError):
    """The dataset directory is missing or not in the expected shape."""


@dataclass(frozen=True, order=True)
class Span:
    """A labelled range of lines in one file, numbered from 1."""

    start: int
    end: int
    categories: tuple[str, ...] = ()

    def overlaps(self, start: int, end: int) -> bool:
        return self.start <= end and start <= self.end


@dataclass(frozen=True)
class LabelledFile:
    """One file of the dataset with the lines reviewers labelled in it."""

    path: str
    repo: str
    size: int
    secrets: tuple[Span, ...] = ()
    others: tuple[Span, ...] = ()

    @property
    def id(self) -> str:
        return self.path

    @property
    def is_secret(self) -> bool:
        """True if reviewers marked at least one line as a real credential."""
        return bool(self.secrets)

    @property
    def split(self) -> str:
        return split_of(self.repo)

    @property
    def in_tests(self) -> bool:
        """True if the file came from a test directory of its project.

        The dataset replaces directory names by the telling words found in
        the original path, so ``data/<repo>/test/<id>.py`` was somewhere
        under a path with "test" in it.
        """
        return "test" in self.path.split("/")[2:-1]


@dataclass(frozen=True)
class CredData:
    """The labelled files found under one dataset directory."""

    root: Path
    files: tuple[LabelledFile, ...]
    missing_files: int
    revision: str | None
    fingerprint: str

    @property
    def secret_spans(self) -> int:
        return sum(len(file.secrets) for file in self.files)

    def only(self, split: str) -> CredData:
        """The same dataset with the files of one split only."""
        if split not in SPLITS:
            raise CredDataError(f"unknown split {split!r}, expected one of {', '.join(SPLITS)}")
        return replace(self, files=tuple(file for file in self.files if file.split == split))


def split_of(repo: str) -> str:
    """Which split a source repository belongs to: about one in five is held out.

    The split is by repository, not by file, so that near-identical files of
    one project cannot sit on both sides. It depends only on the repository
    ID, so it is the same on every machine and for every dataset revision.
    """
    digest = hashlib.sha256(repo.encode("utf-8")).digest()
    return HELD_OUT if digest[0] % 5 == 0 else TUNING


def _number(row: dict[str, str], column: str, source: str) -> int:
    try:
        return int(row[column])
    except ValueError:
        raise CredDataError(f"{source}: {column} is not a number: {row[column]!r}") from None


def _rows(meta: Path) -> Iterator[tuple[str, Span, bool]]:
    for table in sorted(meta.glob("*.csv")):
        with table.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            absent = [column for column in _COLUMNS if column not in (reader.fieldnames or ())]
            if absent:
                raise CredDataError(f"{table.name}: missing column {absent[0]}")
            for number, row in enumerate(reader, start=2):
                source = f"{table.name}:{number}"
                label = row["GroundTruth"]
                if label not in _LABELS:
                    raise CredDataError(f"{source}: unknown label {label!r}")
                start = _number(row, "LineStart", source)
                end = _number(row, "LineEnd", source)
                if not 1 <= start <= end:
                    raise CredDataError(f"{source}: bad line range {start}-{end}")
                categories = tuple(sorted(filter(None, row["Category"].split(":"))))
                yield row["FilePath"], Span(start, end, categories), label == TRUE_LABEL


def _merge(spans: Iterable[Span]) -> tuple[Span, ...]:
    """One span per line range, with the categories of all its rows.

    The metadata can label two values on the same line. Scanners report
    lines, so those rows count as one labelled line here.
    """
    merged: dict[tuple[int, int], set[str]] = {}
    for span in spans:
        merged.setdefault((span.start, span.end), set()).update(span.categories)
    return tuple(
        Span(start, end, tuple(sorted(categories)))
        for (start, end), categories in sorted(merged.items())
    )


def _fingerprint(meta: Path) -> str:
    digest = hashlib.sha256()
    for table in sorted(meta.glob("*.csv")):
        digest.update(table.name.encode("utf-8"))
        # Normalised so that a checkout with CRLF line endings matches.
        digest.update(table.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def _revision(root: Path) -> str | None:
    """The CredData commit the copy was made from, if it was recorded."""
    marker = root / "COMMIT"
    if marker.is_file():
        return marker.read_text(encoding="utf-8").strip()[:40] or None
    return None


def load_creddata(root: Path) -> CredData:
    """Load the labels of every file that is present under ``root``."""
    meta, data = root / "meta", root / "data"
    if not meta.is_dir() or not data.is_dir():
        raise CredDataError(
            f"{root} has no meta/ and data/ directories. Generate the dataset with "
            "CredData's download_data.py and pass the directory that contains them."
        )
    labelled: dict[str, tuple[list[Span], list[Span]]] = {}
    for path, span, is_secret in _rows(meta):
        secrets, others = labelled.setdefault(path, ([], []))
        (secrets if is_secret else others).append(span)
    if not labelled:
        raise CredDataError(f"{meta} holds no labelled lines")
    files: list[LabelledFile] = []
    missing = 0
    for path in sorted(labelled):
        parts = path.split("/")
        location = root.joinpath(*parts)
        if len(parts) < 3 or parts[0] != "data" or ".." in parts:
            raise CredDataError(f"unexpected file path in metadata: {path!r}")
        if not location.is_file():
            missing += 1
            continue
        secrets, others = labelled[path]
        files.append(
            LabelledFile(
                path=path,
                repo=parts[1],
                size=location.stat().st_size,
                secrets=_merge(secrets),
                others=_merge(others),
            )
        )
    return CredData(root, tuple(files), missing, _revision(root), _fingerprint(meta))
