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

import json
import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from benchmark.creddata import CredData, CredDataError, LabelledFile
from benchmark.tools import (
    PREFLIGHT_ALL,
    PREFLIGHT_BLOCKING,
    PREFLIGHT_WITH_TESTS,
    Location,
    ToolFailure,
    ToolResult,
    run_detect_secrets,
    run_gitleaks,
    run_preflight_views,
    run_preflight_with_tests,
)
from benchmark.workspace import stage_copies

# Large enough that start-up time does not dominate, small enough that one
# slow batch does not hold up the rest for long.
BATCH_BYTES = 8 * 1024 * 1024
# A batch is far more than anyone stages for one commit, and several run at
# once. The limit only has to catch a tool that hangs. A limit that a slow
# but working tool can hit would turn its speed into missed credentials.
BATCH_TIMEOUT_SECONDS = 3600.0
TOOL_NAMES = (
    PREFLIGHT_BLOCKING,
    PREFLIGHT_ALL,
    PREFLIGHT_WITH_TESTS,
    "gitleaks",
    "detect-secrets",
)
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


def scan(repo: Path, timeout: float = BATCH_TIMEOUT_SECONDS) -> list[ToolResult]:
    """Run every tool once on the staged changes of ``repo``."""
    results = _guarded(
        (PREFLIGHT_BLOCKING, PREFLIGHT_ALL), lambda: run_preflight_views(repo, timeout=timeout)
    )
    results += _guarded(
        (PREFLIGHT_WITH_TESTS,), lambda: [run_preflight_with_tests(repo, timeout=timeout)]
    )
    results += _guarded(("gitleaks",), lambda: [run_gitleaks(repo, timeout=timeout)])
    results += _guarded(("detect-secrets",), lambda: [run_detect_secrets(repo, timeout=timeout)])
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


def save_findings(run: ExternalRun, path: Path) -> None:
    """Write what every tool reported to ``path``, as positions only.

    A full run takes a while. With the positions saved, the results document
    can be rendered again without running the tools. The file names dataset
    files, so it belongs next to the dataset, not in this repository.
    """
    document = {
        "fingerprint": run.dataset.fingerprint,
        "batches": run.batches,
        "tools": [
            {
                "name": tool.name,
                "version": tool.version,
                "command": tool.command,
                "skipped": tool.skipped,
                "failed_batches": tool.failed_batches,
                "failure": tool.failure,
                "locations": [
                    [location.path, location.line, location.end_line]
                    for location in sorted(tool.locations)
                ],
            }
            for tool in run.tools
        ],
    }
    path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")


def load_findings(dataset: CredData, path: Path) -> ExternalRun:
    """Read positions saved by :func:`save_findings` for this very dataset."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if document["fingerprint"] != dataset.fingerprint:
            raise CredDataError(
                f"{path} was saved for labels {document['fingerprint']}, "
                f"but the dataset has labels {dataset.fingerprint}"
            )
        tools = tuple(
            ToolRun(
                name=tool["name"],
                version=tool["version"],
                command=tool["command"],
                locations=frozenset(Location(*location) for location in tool["locations"]),
                skipped=tool["skipped"],
                failed_batches=tool["failed_batches"],
                failure=tool["failure"],
            )
            for tool in document["tools"]
        )
        return ExternalRun(dataset, tools, document["batches"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CredDataError(f"cannot read saved findings from {path}: {error}") from error
