"""Tests for benchmark scoring."""

from __future__ import annotations

import pytest

from benchmark.dataset import Case, Label
from benchmark.scoring import Score, false_alarms, missed, score


def case(case_id: str, label: Label) -> Case:
    return Case(case_id, label, "category", f"{case_id}.py", "note", "content\n")


CASES = [
    case("s1", Label.SECRET),
    case("s2", Label.SECRET),
    case("s3", Label.SECRET),
    case("b1", Label.BENIGN),
    case("b2", Label.BENIGN),
]


def test_counts_each_outcome() -> None:
    assert score(CASES, {"s1", "s2", "b1"}) == Score(
        true_positives=2, false_positives=1, true_negatives=1, false_negatives=1
    )


def test_metrics() -> None:
    result = score(CASES, {"s1", "s2", "b1"})
    assert result.total == 5
    assert result.precision == pytest.approx(2 / 3)
    assert result.recall == pytest.approx(2 / 3)
    assert result.f1 == pytest.approx(2 / 3)
    assert result.false_positive_rate == pytest.approx(1 / 2)


def test_perfect_tool() -> None:
    result = score(CASES, {"s1", "s2", "s3"})
    assert (result.precision, result.recall, result.f1) == (1.0, 1.0, 1.0)
    assert result.false_positive_rate == 0.0


def test_f1_weighs_precision_and_recall() -> None:
    result = Score(true_positives=1, false_positives=1, true_negatives=0, false_negatives=3)
    assert result.precision == pytest.approx(0.5)
    assert result.recall == pytest.approx(0.25)
    assert result.f1 == pytest.approx(1 / 3)


def test_tool_that_flags_nothing_has_no_precision() -> None:
    result = score(CASES, set())
    assert result.precision is None
    assert result.recall == 0.0
    assert result.f1 is None


def test_tool_that_flags_everything() -> None:
    result = score(CASES, {item.id for item in CASES})
    assert result.recall == 1.0
    assert result.precision == pytest.approx(3 / 5)
    assert result.false_positive_rate == 1.0


def test_only_wrong_reports_score_zero_without_dividing_by_zero() -> None:
    result = score(CASES, {"b1"})
    assert result.precision == 0.0
    assert result.recall == 0.0
    assert result.f1 is None


def test_empty_dataset() -> None:
    result = score([], set())
    assert result.total == 0
    assert result.recall is None
    assert result.false_positive_rate is None


def test_unknown_ids_are_ignored() -> None:
    assert score(CASES, {"s1", "not-a-case"}).true_positives == 1


def test_missed_and_false_alarms_keep_dataset_order() -> None:
    flagged = {"s2", "b2"}
    assert [item.id for item in missed(CASES, flagged)] == ["s1", "s3"]
    assert [item.id for item in false_alarms(CASES, flagged)] == ["b2"]
