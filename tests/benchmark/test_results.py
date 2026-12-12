"""Keeps the published results honest."""

from __future__ import annotations

from benchmark.__main__ import RESULTS_PATH
from benchmark.dataset import fingerprint, load_cases
from benchmark.report import summary_table
from benchmark.runner import run_benchmark
from benchmark.tools import RUNNERS


def test_published_results_match_a_fresh_run_of_preflight() -> None:
    """A rule or dataset change must come with regenerated results.

    Only preflight's rows are compared: the other scanners are optional and
    their numbers depend on the installed version.
    """
    cases = load_cases()
    own_runners = [runner for runner in RUNNERS if runner[0].startswith("git-preflight")]
    benchmark = run_benchmark(cases, own_runners)
    published = RESULTS_PATH.read_text(encoding="utf-8")
    hint = "run `python -m benchmark --write` and commit benchmark/RESULTS.md"
    assert f"fingerprint `{fingerprint(cases)}`" in published, hint
    rows = summary_table(benchmark).splitlines()[2:]
    assert len(rows) == 2
    for row in rows:
        assert row in published, hint


def test_published_results_name_every_tool() -> None:
    published = RESULTS_PATH.read_text(encoding="utf-8")
    for name, _ in RUNNERS:
        assert f"| {name} |" in published
