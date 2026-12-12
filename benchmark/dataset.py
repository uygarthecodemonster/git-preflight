"""Loads the labelled benchmark cases."""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any

from benchmark.generate import TemplateError, render

DEFAULT_PATH = Path(__file__).with_name("cases.toml")
_REQUIRED = ("id", "label", "category", "path", "note", "content")
_ALLOWED = frozenset({*_REQUIRED, "before"})
_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class Label(StrEnum):
    """Ground truth for a case."""

    SECRET = "secret"
    BENIGN = "benign"


class DatasetError(ValueError):
    """The dataset file is malformed."""


@dataclass(frozen=True)
class Case:
    """One labelled diff: a file that a change adds or modifies."""

    id: str
    label: Label
    category: str
    path: str
    note: str
    content: str
    before: str | None = None

    @property
    def is_secret(self) -> bool:
        return self.label is Label.SECRET


def load_cases(path: Path = DEFAULT_PATH) -> list[Case]:
    """Read and validate the dataset, generating every templated value."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise DatasetError(f"{path}: invalid TOML: {error}") from error
    raw_cases = data.get("case")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise DatasetError(f"{path}: expected a list of [[case]] tables")
    cases: list[Case] = []
    seen: set[str] = set()
    for number, raw in enumerate(raw_cases, start=1):
        case = _parse_case(raw, f"{path}: case {number}")
        if case.id in seen:
            raise DatasetError(f"{path}: duplicate case id {case.id!r}")
        seen.add(case.id)
        cases.append(case)
    return cases


def _parse_case(raw: dict[str, Any], where: str) -> Case:
    for key in _REQUIRED:
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise DatasetError(f"{where}: {key!r} must be a non-empty string")
    unknown = sorted(set(raw) - _ALLOWED)
    if unknown:
        raise DatasetError(f"{where}: unknown field {unknown[0]!r}")
    case_id = raw["id"]
    if not _ID.fullmatch(case_id):
        raise DatasetError(f"{where}: id {case_id!r} must be lowercase words joined by hyphens")
    if raw["label"] not in tuple(Label):
        raise DatasetError(f"{where}: label must be 'secret' or 'benign', not {raw['label']!r}")
    file_path = PurePosixPath(raw["path"])
    if file_path.is_absolute() or ".." in file_path.parts or "\\" in raw["path"]:
        raise DatasetError(f"{where}: path {raw['path']!r} must be relative, with forward slashes")
    before = raw.get("before")
    if before is not None and not isinstance(before, str):
        raise DatasetError(f"{where}: 'before' must be a string")
    try:
        content = render(raw["content"], case_id)
        # The same seed keeps values that exist on both sides identical.
        rendered_before = render(before, case_id) if before is not None else None
    except TemplateError as error:
        raise DatasetError(f"{where}: {error}") from error
    if content == rendered_before:
        raise DatasetError(f"{where}: 'before' and 'content' are identical, so there is no diff")
    return Case(
        id=case_id,
        label=Label(raw["label"]),
        category=raw["category"],
        path=raw["path"],
        note=raw["note"],
        content=content,
        before=rendered_before,
    )


def fingerprint(cases: list[Case]) -> str:
    """A short digest of everything the tools are scored on.

    Results are only comparable between runs that report the same value.
    """
    digest = hashlib.sha256()
    for case in cases:
        for part in (case.id, case.label.value, case.path, case.before or "", case.content):
            digest.update(part.encode("utf-8"))
            digest.update(b"\x00")
    return digest.hexdigest()[:12]
