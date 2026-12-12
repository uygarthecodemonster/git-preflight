"""Scores tool findings against labelled lines, the way CredData is labelled.

The synthetic benchmark scores whole cases. CredData labels lines, and the
numbers its maintainers publish count lines, so this module does too:

- A labelled credential is *found* when a finding of the tool touches its
  line range. Recall is the share of labelled credentials that were found.
- A report is *true* when it touches a labelled credential. Precision is
  the share of the tool's reports that are true.

A report that is not true lands on one of two kinds of line, and the two
are kept apart. A line that reviewers labelled "not a credential" is a
false positive beyond doubt. A line that nobody labelled is only a false
positive by assumption: the labels were made from the output of other
scanners, so a real credential that none of them reported has no label.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from benchmark.creddata import LabelledFile, Span
from benchmark.tools import Location


@dataclass(frozen=True)
class LineScore:
    """How one tool did against the labelled lines."""

    found: int = 0
    missed: int = 0
    true_reports: int = 0
    labelled_false: int = 0
    unlabelled: int = 0

    @property
    def secrets(self) -> int:
        return self.found + self.missed

    @property
    def reports(self) -> int:
        return self.true_reports + self.labelled_false + self.unlabelled

    @property
    def recall(self) -> float | None:
        return self.found / self.secrets if self.secrets else None

    @property
    def precision(self) -> float | None:
        """Counts every report without a "credential" label as wrong."""
        return self.true_reports / self.reports if self.reports else None

    @property
    def precision_on_labelled(self) -> float | None:
        """Ignores reports on lines that nobody labelled."""
        labelled = self.true_reports + self.labelled_false
        return self.true_reports / labelled if labelled else None

    @property
    def f1(self) -> float | None:
        precision, recall = self.precision, self.recall
        if precision is None or recall is None or precision + recall == 0:
            return None
        return 2 * precision * recall / (precision + recall)


def _by_path(locations: Iterable[Location]) -> Mapping[str, list[Location]]:
    grouped: dict[str, list[Location]] = defaultdict(list)
    for location in set(locations):
        grouped[location.path].append(location)
    return grouped


def _touches(spans: Iterable[Span], location: Location) -> bool:
    return any(span.overlaps(location.line, location.end_line) for span in spans)


def _found(span: Span, reports: Iterable[Location]) -> bool:
    return any(span.overlaps(report.line, report.end_line) for report in reports)


def score_lines(files: Iterable[LabelledFile], locations: Iterable[Location]) -> LineScore:
    """Compare the positions a tool reported with the labels of ``files``.

    Reports in files that are not in ``files`` are ignored, so a subset of
    the dataset can be scored with the findings of a full run.
    """
    grouped = _by_path(locations)
    found = missed = true_reports = labelled_false = unlabelled = 0
    for file in files:
        reports = grouped.get(file.path, [])
        for span in file.secrets:
            if _found(span, reports):
                found += 1
            else:
                missed += 1
        for report in reports:
            if _touches(file.secrets, report):
                true_reports += 1
            elif _touches(file.others, report):
                labelled_false += 1
            else:
                unlabelled += 1
    return LineScore(found, missed, true_reports, labelled_false, unlabelled)


def recall_by_category(
    files: Iterable[LabelledFile], locations: Iterable[Location]
) -> dict[str, tuple[int, int]]:
    """For each label category: how many credentials were found, and how many exist.

    A credential labelled with several categories counts in each of them.
    """
    grouped = _by_path(locations)
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for file in files:
        reports = grouped.get(file.path, [])
        for span in file.secrets:
            hit = _found(span, reports)
            for category in span.categories or ("(none)",):
                totals[category][1] += 1
                totals[category][0] += hit
    return {category: (found, total) for category, (found, total) in sorted(totals.items())}
