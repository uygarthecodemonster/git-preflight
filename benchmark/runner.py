"""Runs the whole benchmark: stage the cases, run the tools, score them."""

from __future__ import annotations

import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from benchmark.dataset import Case
from benchmark.scoring import Score, score
from benchmark.tools import RUNNERS, Runner, ToolResult, run_all
from benchmark.workspace import cases_for_paths, materialise


@dataclass(frozen=True)
class Outcome:
    """One tool's result, mapped back to cases and scored."""

    result: ToolResult
    flagged: frozenset[str] = frozenset()
    score: Score | None = None

    @property
    def name(self) -> str:
        return self.result.name


@dataclass(frozen=True)
class Benchmark:
    """Everything a report needs."""

    cases: tuple[Case, ...]
    outcomes: tuple[Outcome, ...]

    @property
    def ran(self) -> tuple[Outcome, ...]:
        return tuple(outcome for outcome in self.outcomes if outcome.score is not None)

    @property
    def skipped(self) -> tuple[Outcome, ...]:
        return tuple(outcome for outcome in self.outcomes if outcome.score is None)


def run_benchmark(
    cases: Sequence[Case], runners: Sequence[tuple[str, Runner]] = RUNNERS
) -> Benchmark:
    """Stage every case in a temporary repository and score every tool on it."""
    # Git marks its object files read-only, which makes cleanup fail on Windows.
    with tempfile.TemporaryDirectory(prefix="preflight-bench-", ignore_cleanup_errors=True) as tmp:
        repo = Path(tmp) / "repo"
        directories = materialise(cases, repo)
        results = run_all(repo, runners)
    outcomes = []
    for result in results:
        if result.flagged_paths is None:
            outcomes.append(Outcome(result))
            continue
        flagged = frozenset(cases_for_paths(result.flagged_paths, directories))
        outcomes.append(Outcome(result, flagged, score(cases, flagged)))
    return Benchmark(tuple(cases), tuple(outcomes))
