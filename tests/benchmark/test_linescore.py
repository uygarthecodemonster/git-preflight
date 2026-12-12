"""Tests for scoring findings against labelled lines."""

from __future__ import annotations

import pytest

from benchmark.creddata import LabelledFile, Span
from benchmark.linescore import LineScore, recall_by_category, score_lines
from benchmark.tools import Location

SOURCE = LabelledFile(
    path="data/r1/src/a.py",
    repo="r1",
    size=100,
    secrets=(Span(3, 3, ("Password",)), Span(10, 10, ("Token", "Secret"))),
    others=(Span(20, 20, ("Key",)),),
)
KEY = LabelledFile(
    path="data/r1/src/key.pem",
    repo="r1",
    size=100,
    secrets=(Span(1, 28, ("PEM Private Key",)),),
)
CLEAN = LabelledFile(path="data/r2/src/b.go", repo="r2", size=100, others=(Span(5, 5, ("Key",)),))
FILES = (SOURCE, KEY, CLEAN)


def at(path: str, line: int, end: int | None = None) -> Location:
    return Location.at(path, line, end)


class TestScoreLines:
    def test_nothing_reported(self) -> None:
        assert score_lines(FILES, []) == LineScore(found=0, missed=3)

    def test_a_report_on_a_labelled_credential_is_true(self) -> None:
        result = score_lines(FILES, [at(SOURCE.path, 3)])
        assert result == LineScore(found=1, missed=2, true_reports=1)

    def test_a_report_on_a_line_labelled_false_is_a_false_positive(self) -> None:
        result = score_lines(FILES, [at(SOURCE.path, 20), at(CLEAN.path, 5)])
        assert result == LineScore(found=0, missed=3, labelled_false=2)

    def test_a_report_on_an_unlabelled_line_is_kept_apart(self) -> None:
        result = score_lines(FILES, [at(SOURCE.path, 7)])
        assert result == LineScore(found=0, missed=3, unlabelled=1)

    def test_any_line_of_a_multi_line_credential_finds_it(self) -> None:
        assert score_lines([KEY], [at(KEY.path, 1)]).found == 1
        assert score_lines([KEY], [at(KEY.path, 28)]).found == 1
        assert score_lines([KEY], [at(KEY.path, 29)]) == LineScore(missed=1, unlabelled=1)

    def test_a_multi_line_report_finds_what_it_covers(self) -> None:
        result = score_lines([SOURCE], [at(SOURCE.path, 2, 11)])
        assert result == LineScore(found=2, missed=0, true_reports=1)

    def test_two_reports_on_one_credential_find_it_once(self) -> None:
        result = score_lines([KEY], [at(KEY.path, 1), at(KEY.path, 2)])
        assert result == LineScore(found=1, true_reports=2)

    def test_repeated_reports_of_one_position_count_once(self) -> None:
        result = score_lines([SOURCE], [at(SOURCE.path, 3), at(SOURCE.path, 3)])
        assert result.true_reports == 1

    def test_reports_outside_the_given_files_are_ignored(self) -> None:
        result = score_lines([CLEAN], [at(SOURCE.path, 3), at("data/r9/x.py", 1)])
        assert result == LineScore()


class TestRates:
    SCORE = LineScore(found=6, missed=2, true_reports=6, labelled_false=2, unlabelled=4)

    def test_recall(self) -> None:
        assert self.SCORE.secrets == 8
        assert self.SCORE.recall == 0.75

    def test_precision_counts_unlabelled_reports_as_wrong(self) -> None:
        assert self.SCORE.reports == 12
        assert self.SCORE.precision == 0.5

    def test_precision_on_labelled_lines_leaves_them_out(self) -> None:
        assert self.SCORE.precision_on_labelled == 0.75

    def test_f1(self) -> None:
        assert self.SCORE.f1 == pytest.approx(0.6)

    def test_undefined_rates(self) -> None:
        empty = LineScore()
        assert empty.recall is None
        assert empty.precision is None
        assert empty.precision_on_labelled is None
        assert empty.f1 is None
        assert LineScore(missed=3, unlabelled=2).f1 is None


def test_recall_by_category() -> None:
    reports = [at(SOURCE.path, 10), at(KEY.path, 5)]
    assert recall_by_category(FILES, reports) == {
        "PEM Private Key": (1, 1),
        "Password": (0, 1),
        "Secret": (1, 1),
        "Token": (1, 1),
    }


def test_a_credential_without_a_category_is_still_counted() -> None:
    file = LabelledFile(path="data/r/x", repo="r", size=1, secrets=(Span(1, 1),))
    assert recall_by_category([file], []) == {"(none)": (0, 1)}
