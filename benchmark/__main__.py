"""Command-line entry point: ``python -m benchmark``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console
from rich.table import Table

from benchmark.dataset import DatasetError, load_cases
from benchmark.report import percent, render_markdown
from benchmark.runner import Benchmark, run_benchmark
from benchmark.workspace import WorkspaceError

RESULTS_PATH = Path(__file__).with_name("RESULTS.md")


def _print_summary(benchmark: Benchmark, console: Console) -> None:
    table = Table(title=f"{len(benchmark.cases)} cases")
    for column in ("Tool", "Precision", "Recall", "F1", "TP", "FP", "FN", "TN"):
        table.add_column(column, justify="left" if column == "Tool" else "right")
    for outcome in benchmark.ran:
        result = outcome.score
        assert result is not None
        table.add_row(
            outcome.name,
            percent(result.precision),
            percent(result.recall),
            percent(result.f1),
            str(result.true_positives),
            str(result.false_positives),
            str(result.false_negatives),
            str(result.true_negatives),
        )
    console.print(table)
    for outcome in benchmark.skipped:
        console.print(f"Skipped {outcome.name}: {outcome.result.skipped}", markup=False)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m benchmark",
        description="Compare secret scanners on the labelled dataset in benchmark/cases.toml.",
    )
    parser.add_argument(
        "--write", action="store_true", help="update benchmark/RESULTS.md with the results"
    )
    arguments = parser.parse_args(argv)
    console = Console()
    try:
        benchmark = run_benchmark(load_cases())
    except (DatasetError, WorkspaceError) as error:
        console.print(f"benchmark: error: {error}", markup=False)
        return 2
    _print_summary(benchmark, console)
    if arguments.write:
        RESULTS_PATH.write_text(render_markdown(benchmark), encoding="utf-8", newline="\n")
        console.print(f"Wrote {RESULTS_PATH}", markup=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
