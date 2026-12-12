"""Runs the scanners on CredData, a dataset this project did not write.

Every labelled file is turned into a "new file added" change: copied into a
throwaway repository under its dataset path and staged. Each tool then
checks what is staged, exactly as in the synthetic benchmark. The files are
handled in batches, because the dataset is about a gigabyte and a single
change of that size is more than a pre-commit tool is built for.

Only the positions of findings leave this module. Matched text is never
kept, printed or written anywhere.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from benchmark.creddata import CredData, LabelledFile
from benchmark.tools import (
    PREFLIGHT_ALL,
    PREFLIGHT_BLOCKING,
    Location,
    ToolFailure,
    ToolResult,
    run_detect_secrets,
    run_gitleaks,
    run_preflight_views,
)
from benchmark.workspace import stage_copies

# Small enough for the slowest tool to finish one batch well inside its time
# limit, large enough that start-up time does not dominate.
BATCH_BYTES = 24 * 1024 * 1024
TOOL_NAMES = (PREFLIGHT_BLOCKING, PREFLIGHT_ALL, "gitleaks", "detect-secrets")
_FAILED = "failed: "

Scan = Callable[[Path], Sequence[ToolResult]]
Progress = Callable[[int, int], None]


@dataclass(frozen=True)
class ToolRun:
    """Everything one tool reported across all batches."""

    name: str
    version: str | None = None
    command: str = ""
    locations: frozenset[Location] = frozenset()
    skipped: str | None = None
    failed_batches: int = 0
    failure: str | None = None

    @property
    def ran(self) -> bool:
        return self.skipped is None


@dataclass(frozen=True)
class ExternalRun:
    """The dataset, and what each tool reported on it."""

    dataset: CredData
    tools: tuple[ToolRun, ...]
    batches: int

    @property
    def ran(self) -> tuple[ToolRun, ...]:
        return tuple(tool for tool in self.tools if tool.ran)


def make_batches(
    files: Sequence[LabelledFile], limit: int = BATCH_BYTES
) -> list[tuple[LabelledFile, ...]]:
    """Split ``files`` into consecutive groups of at most ``limit`` bytes.

    A file larger than the limit gets a batch of its own.
    """
    batches: list[tuple[LabelledFile, ...]] = []
    current: list[LabelledFile] = []
    size = 0
    for file in files:
        if current and size + file.size > limit:
            batches.append(tuple(current))
            current, size = [], 0
        current.append(file)
        size += file.size
    if current:
        batches.append(tuple(current))
    return batches


def _guarded(names: Sequence[str], run: Callable[[], Sequence[ToolResult]]) -> list[ToolResult]:
    try:
        return list(run())
    except ToolFailure as error:
        return [ToolResult(name, skipped=f"{_FAILED}{error}") for name in names]


def scan(repo: Path) -> list[ToolResult]:
    """Run every tool once on the staged changes of ``repo``."""
    results = _guarded((PREFLIGHT_BLOCKING, PREFLIGHT_ALL), lambda: run_preflight_views(repo))
    results += _guarded(("gitleaks",), lambda: [run_gitleaks(repo)])
    results += _guarded(("detect-secrets",), lambda: [run_detect_secrets(repo)])
    return results


def _scan_batch(root: Path, batch: Sequence[LabelledFile], scanner: Scan) -> list[ToolResult]:
    # Git marks its object files read-only, which makes cleanup fail on Windows.
    with tempfile.TemporaryDirectory(prefix="preflight-ext-", ignore_cleanup_errors=True) as tmp:
        repo = Path(tmp) / "repo"
        stage_copies(repo, ((file.path, root.joinpath(*file.path.split("/"))) for file in batch))
        return list(scanner(repo))


def _combine(name: str, results: Sequence[ToolResult]) -> ToolRun:
    done = [result for result in results if result.ran]
    failures = [
        result.skipped
        for result in results
        if result.skipped is not None and result.skipped.startswith(_FAILED)
    ]
    if not done:
        reasons = [result.skipped for result in results if result.skipped]
        reason = reasons[0] if reasons else "no batch was scanned"
        return ToolRun(name, skipped=reason, failed_batches=len(failures))
    return ToolRun(
        name=name,
        version=done[0].version,
        command=done[0].command,
        locations=frozenset(location for result in done for location in result.locations),
        failed_batches=len(failures),
        failure=failures[0] if failures else None,
    )


def run_external(
    dataset: CredData,
    *,
    jobs: int = 1,
    limit: int = BATCH_BYTES,
    scanner: Scan = scan,
    progress: Progress | None = None,
) -> ExternalRun:
    """Stage the dataset batch by batch and collect what each tool reports."""
    batches = make_batches(dataset.files, limit)
    collected: dict[str, list[ToolResult]] = {name: [] for name in TOOL_NAMES}

    def work(batch: Sequence[LabelledFile]) -> list[ToolResult]:
        return _scan_batch(dataset.root, batch, scanner)

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for number, results in enumerate(pool.map(work, batches), start=1):
            for result in results:
                collected.setdefault(result.name, []).append(result)
            if progress is not None:
                progress(number, len(batches))
    tools = tuple(_combine(name, results) for name, results in collected.items())
    return ExternalRun(dataset, tools, len(batches))
