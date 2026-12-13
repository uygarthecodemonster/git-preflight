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
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from benchmark.creddata import SPLITS, CredData, CredDataError, LabelledFile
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
# This repository, whose commit a run records.
REPOSITORY = Path(__file__).resolve().parent.parent
# How a run of every file, not one split, is named.
WHOLE_DATASET = "the whole dataset"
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
    """The dataset, and what each tool reported on it.

    ``split`` names the one split that was run, and ``dataset`` then holds
    only its files. None means the whole dataset.
    """

    dataset: CredData
    tools: tuple[ToolRun, ...]
    batches: int
    split: str | None = None
    # The commit of this repository each part was measured at, by split, or
    # under WHOLE_DATASET for a run of everything. Empty when not recorded.
    commits: tuple[tuple[str, str], ...] = ()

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


def source_commit(root: Path = REPOSITORY) -> str | None:
    """The commit checked out in ``root``, noting uncommitted changes; None outside Git."""
    try:
        head = _git(root, "rev-parse", "--short=7", "HEAD")
        changed = _git(root, "status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.CalledProcessError):
        return None
    return f"{head} with uncommitted changes" if changed else head


def _git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *arguments], capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def run_external(
    dataset: CredData,
    *,
    jobs: int = 1,
    limit: int = BATCH_BYTES,
    scanner: Scan = scan,
    progress: Progress | None = None,
    split: str | None = None,
    commit: str | None = None,
) -> ExternalRun:
    """Stage the dataset batch by batch and collect what each tool reports.

    With ``split``, only the files of that split are staged and scored.
    ``commit`` records which version of preflight and of this benchmark ran.
    """
    if split is not None:
        dataset = dataset.only(split)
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
    commits = ((split or WHOLE_DATASET, commit),) if commit else ()
    return ExternalRun(dataset, tools, len(batches), split, commits)


def merge_runs(dataset: CredData, runs: Sequence[ExternalRun]) -> ExternalRun:
    """Combine one run of each split into a run on the whole dataset.

    Each split is run on its own so that the held-out split can be run once,
    after detection was developed on the tuning split.
    """
    splits = sorted(run.split or WHOLE_DATASET for run in runs)
    if splits != sorted(SPLITS):
        raise CredDataError(
            f"saved findings cover {', '.join(splits)}; merging needs one run of each split"
        )
    names = list(dict.fromkeys(tool.name for run in runs for tool in run.tools))
    tools = []
    for name in names:
        parts = [tool for run in runs for tool in run.tools if tool.name == name]
        tools.append(_merge_tool(name, parts, missing=len(runs) - len(parts)))
    commits = tuple(pair for run in runs for pair in run.commits)
    return ExternalRun(dataset, tuple(tools), sum(run.batches for run in runs), commits=commits)


def _merge_tool(name: str, parts: Sequence[ToolRun], missing: int) -> ToolRun:
    ran = [part for part in parts if part.ran]
    if missing or len(ran) < len(parts):
        reasons = [part.skipped for part in parts if part.skipped] or ["not run on every split"]
        return ToolRun(name, skipped=reasons[0])
    failures = [part.failure for part in ran if part.failure]
    return ToolRun(
        name=name,
        version=ran[0].version,
        command=ran[0].command,
        locations=frozenset().union(*(part.locations for part in ran)),
        failed_batches=sum(part.failed_batches for part in ran),
        failure=failures[0] if failures else None,
    )


def save_findings(run: ExternalRun, path: Path) -> None:
    """Write what every tool reported to ``path``, as positions only.

    A full run takes a while. With the positions saved, the results document
    can be rendered again without running the tools. The file names dataset
    files, so it belongs next to the dataset, not in this repository.
    """
    document = {
        "fingerprint": run.dataset.fingerprint,
        "split": run.split,
        "commits": dict(run.commits),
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
    """Read positions saved by :func:`save_findings` for this very dataset.

    Findings of one split come back with the dataset narrowed to that split.
    """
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
        split = document.get("split")
        scored = dataset if split is None else dataset.only(split)
        commits = tuple(
            (str(key), str(value)) for key, value in document.get("commits", {}).items()
        )
        return ExternalRun(scored, tools, document["batches"], split, commits)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CredDataError(f"cannot read saved findings from {path}: {error}") from error
