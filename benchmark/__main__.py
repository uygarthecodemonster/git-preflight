"""Command-line entry point: ``python -m benchmark``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console
from rich.table import Table

from benchmark.creddata import CredDataError, load_creddata
from benchmark.dataset import DatasetError, load_cases
from benchmark.external import ExternalRun, load_findings, run_external, save_findings
from benchmark.external_report import render_external
from benchmark.linescore import score_lines
from benchmark.report import percent, render_markdown
from benchmark.runner import Benchmark, run_benchmark
from benchmark.workspace import WorkspaceError

RESULTS_PATH = Path(__file__).with_name("RESULTS.md")
CREDDATA_RESULTS_PATH = Path(__file__).with_name("RESULTS-CREDDATA.md")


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


def _print_external(run: ExternalRun, console: Console) -> None:
    table = Table(title=f"CredData: {run.dataset.secret_spans:,} labelled credentials")
    for column in ("Tool", "Precision", "Recall", "F1", "Found", "Missed", "Reports"):
        table.add_column(column, justify="left" if column == "Tool" else "right")
    for tool in run.ran:
        result = score_lines(run.dataset.files, tool.locations)
        table.add_row(
            tool.name,
            percent(result.precision),
            percent(result.recall),
            percent(result.f1),
            f"{result.found:,}",
            f"{result.missed:,}",
            f"{result.reports:,}",
        )
    console.print(table)
    for tool in run.tools:
        if not tool.ran:
            console.print(f"Skipped {tool.name}: {tool.skipped}", markup=False)
        elif tool.failed_batches:
            console.print(
                f"{tool.name} failed on {tool.failed_batches} of {run.batches} batches: "
                f"{tool.failure}",
                markup=False,
            )


def _run_creddata(
    directory: Path, jobs: int, write: bool, findings: Path | None, console: Console
) -> int:
    try:
        dataset = load_creddata(directory)
        if findings is not None and findings.is_file():
            run = load_findings(dataset, findings)
            console.print(f"Read saved findings from {findings}", markup=False)
        else:
            run = run_external(
                dataset,
                jobs=jobs,
                progress=lambda done, total: console.print(
                    f"batch {done} of {total}", markup=False
                ),
            )
            if findings is not None:
                save_findings(run, findings)
                console.print(f"Saved findings to {findings}", markup=False)
    except (CredDataError, WorkspaceError) as error:
        console.print(f"benchmark: error: {error}", markup=False)
        return 2
    _print_external(run, console)
    if write:
        CREDDATA_RESULTS_PATH.write_text(render_external(run), encoding="utf-8", newline="\n")
        console.print(f"Wrote {CREDDATA_RESULTS_PATH}", markup=False)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m benchmark",
        description="Compare secret scanners on the labelled dataset in benchmark/cases.toml, "
        "or on a downloaded copy of CredData.",
    )
    parser.add_argument(
        "--write", action="store_true", help="update the results file with the results"
    )
    parser.add_argument(
        "--creddata",
        metavar="DIR",
        type=Path,
        help="run on Samsung's CredData instead: the directory that holds its meta/ and "
        "data/ directories. Keep it outside this repository.",
    )
    parser.add_argument(
        "--jobs", type=int, default=4, help="batches to scan at the same time (CredData only)"
    )
    parser.add_argument(
        "--findings",
        metavar="FILE",
        type=Path,
        help="CredData only: reuse the finding positions saved in FILE if it exists, "
        "otherwise run the tools and save them there. Keep it outside this repository.",
    )
    arguments = parser.parse_args(argv)
    console = Console()
    if arguments.creddata is not None:
        return _run_creddata(
            arguments.creddata, arguments.jobs, arguments.write, arguments.findings, console
        )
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
