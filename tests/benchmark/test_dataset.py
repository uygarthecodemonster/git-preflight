"""Tests for the benchmark dataset and its loader."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from benchmark.dataset import DEFAULT_PATH, Case, DatasetError, Label, fingerprint, load_cases
from preflight.rules.secrets.tokens import find_known_tokens

CATEGORIES = {
    Label.SECRET: {
        "provider-token",
        "private-key",
        "credential-in-url",
        "credential-assignment",
        "unlabelled-random",
    },
    Label.BENIGN: {
        "placeholder",
        "reference",
        "lockfile-hash",
        "encoded-blob",
        "public-key",
        "identifier",
        "test-fixture",
        "ordinary-code",
    },
}

VALID = """
[[case]]
id = "one"
label = "secret"
category = "provider-token"
path = "a.py"
note = "A note."
content = '''
KEY = "%%random(40)%%"
'''
"""


@pytest.fixture(scope="module")
def cases() -> list[Case]:
    return load_cases()


def load_text(tmp_path: Path, text: str) -> list[Case]:
    path = tmp_path / "cases.toml"
    path.write_text(text, encoding="utf-8")
    return load_cases(path)


class TestShippedDataset:
    def test_has_at_least_sixty_cases(self, cases: list[Case]) -> None:
        assert len(cases) >= 60

    def test_both_labels_are_well_represented(self, cases: list[Case]) -> None:
        counts = Counter(case.label for case in cases)
        assert counts[Label.SECRET] >= 25
        assert counts[Label.BENIGN] >= 25

    def test_every_category_belongs_to_its_label(self, cases: list[Case]) -> None:
        for case in cases:
            assert case.category in CATEGORIES[case.label], case.id

    def test_every_category_is_used(self, cases: list[Case]) -> None:
        used = {case.category for case in cases}
        assert used == CATEGORIES[Label.SECRET] | CATEGORIES[Label.BENIGN]

    def test_no_template_is_left_unrendered(self, cases: list[Case]) -> None:
        for case in cases:
            assert "%%" not in case.content, case.id
            assert "%%" not in (case.before or ""), case.id

    def test_content_ends_with_a_newline(self, cases: list[Case]) -> None:
        for case in cases:
            assert case.content.endswith("\n"), case.id

    def test_file_holds_no_token_shaped_string(self) -> None:
        """Push protection scans the raw file, not what the loader makes of it."""
        for number, line in enumerate(DEFAULT_PATH.read_text(encoding="utf-8").splitlines(), 1):
            literal = [
                match
                for match in find_known_tokens(line)
                # A match made of a template marker is the template, not a token.
                if "%%" not in line[match.start : match.end]
            ]
            assert literal == [], f"cases.toml:{number}"

    def test_loading_is_deterministic(self, cases: list[Case]) -> None:
        assert fingerprint(load_cases()) == fingerprint(cases)

    def test_generated_values_differ_between_cases(self, cases: list[Case]) -> None:
        by_id = {case.id: case for case in cases}
        first = by_id["aws-keypair-python-settings"].content
        second = by_id["aws-keypair-env-file"].content
        assert first.split('"')[3] not in second

    def test_modification_cases_keep_shared_lines_identical(self, cases: list[Case]) -> None:
        modified = [case for case in cases if case.before is not None]
        assert modified
        for case in modified:
            assert case.before is not None
            assert set(case.before.splitlines()) & set(case.content.splitlines()), case.id


class TestLoader:
    def test_valid_case(self, tmp_path: Path) -> None:
        (case,) = load_text(tmp_path, VALID)
        assert case.id == "one"
        assert case.is_secret
        assert case.before is None
        assert case.content.startswith('KEY = "')
        assert case.content.endswith('"\n')

    def test_before_is_rendered_too(self, tmp_path: Path) -> None:
        text = VALID + "before = '''\nKEY = None\n'''\n"
        (case,) = load_text(tmp_path, text)
        assert case.before == "KEY = None\n"

    @pytest.mark.parametrize(
        ("old", "new", "message"),
        [
            ('label = "secret"', 'label = "maybe"', "label must be 'secret' or 'benign'"),
            ('id = "one"', 'id = "Not Valid"', "must be lowercase words joined by hyphens"),
            ('path = "a.py"', 'path = "../a.py"', "must be relative"),
            ('path = "a.py"', 'path = "/etc/a.py"', "must be relative"),
            ('note = "A note."', 'note = ""', "'note' must be a non-empty string"),
            ('note = "A note."', 'note = "A note."\nextra = "x"', "unknown field 'extra'"),
            ("%%random(40)%%", "%%nonsense%%", "unknown generator 'nonsense'"),
        ],
    )
    def test_invalid_case(self, tmp_path: Path, old: str, new: str, message: str) -> None:
        assert old in VALID
        with pytest.raises(DatasetError, match=message):
            load_text(tmp_path, VALID.replace(old, new))

    def test_missing_field(self, tmp_path: Path) -> None:
        with pytest.raises(DatasetError, match="'category' must be a non-empty string"):
            load_text(tmp_path, VALID.replace('category = "provider-token"\n', ""))

    def test_duplicate_id(self, tmp_path: Path) -> None:
        with pytest.raises(DatasetError, match="duplicate case id 'one'"):
            load_text(tmp_path, VALID + VALID)

    def test_before_equal_to_content(self, tmp_path: Path) -> None:
        text = VALID.replace("%%random(40)%%", "x") + "before = '''\nKEY = \"x\"\n'''\n"
        with pytest.raises(DatasetError, match="there is no diff"):
            load_text(tmp_path, text)

    def test_empty_file(self, tmp_path: Path) -> None:
        with pytest.raises(DatasetError, match=r"expected a list of \[\[case\]\] tables"):
            load_text(tmp_path, "")

    def test_malformed_toml(self, tmp_path: Path) -> None:
        with pytest.raises(DatasetError, match="invalid TOML"):
            load_text(tmp_path, "[[case]\n")


def test_fingerprint_changes_with_the_content(tmp_path: Path) -> None:
    first = load_text(tmp_path, VALID)
    second = load_text(tmp_path, VALID.replace("a.py", "b.py"))
    assert fingerprint(first) != fingerprint(second)
    assert len(fingerprint(first)) == 12
