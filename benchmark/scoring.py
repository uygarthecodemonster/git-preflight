"""Precision, recall and F1 at the level of whole cases."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Protocol

from benchmark.dataset import Case


class Labelled(Protocol):
    """Anything with an ID and a ground truth: a synthetic case or a dataset file."""

    @property
    def id(self) -> str: ...

    @property
    def is_secret(self) -> bool: ...


@dataclass(frozen=True)
class Score:
    """How one tool did on a set of cases.

    A case counts as flagged when the tool reports at least one secret in
    it. Scoring whole cases, not individual findings, keeps tools comparable
    that split or merge their reports differently.
    """

    true_positives: int = 0
    false_positives: int = 0
    true_negatives: int = 0
    false_negatives: int = 0

    @property
    def total(self) -> int:
        return (
            self.true_positives + self.false_positives + self.true_negatives + self.false_negatives
        )

    @property
    def precision(self) -> float | None:
        """Of the cases the tool flagged, the share that hold a secret."""
        flagged = self.true_positives + self.false_positives
        return self.true_positives / flagged if flagged else None

    @property
    def recall(self) -> float | None:
        """Of the cases that hold a secret, the share the tool flagged."""
        secrets = self.true_positives + self.false_negatives
        return self.true_positives / secrets if secrets else None

    @property
    def f1(self) -> float | None:
        """The harmonic mean of precision and recall."""
        precision, recall = self.precision, self.recall
        if precision is None or recall is None or precision + recall == 0:
            return None
        return 2 * precision * recall / (precision + recall)

    @property
    def false_positive_rate(self) -> float | None:
        """Of the benign cases, the share the tool flagged anyway."""
        benign = self.false_positives + self.true_negatives
        return self.false_positives / benign if benign else None


def score(cases: Iterable[Labelled], flagged: Collection[str]) -> Score:
    """Compare the case IDs a tool flagged with the ground truth."""
    counts = {"tp": 0, "fp": 0, "tn": 0, "fn": 0}
    for case in cases:
        reported = case.id in flagged
        if case.is_secret:
            counts["tp" if reported else "fn"] += 1
        else:
            counts["fp" if reported else "tn"] += 1
    return Score(counts["tp"], counts["fp"], counts["tn"], counts["fn"])


def missed(cases: Iterable[Case], flagged: Collection[str]) -> list[Case]:
    """Secret cases the tool did not flag."""
    return [case for case in cases if case.is_secret and case.id not in flagged]


def false_alarms(cases: Iterable[Case], flagged: Collection[str]) -> list[Case]:
    """Benign cases the tool flagged."""
    return [case for case in cases if not case.is_secret and case.id in flagged]
