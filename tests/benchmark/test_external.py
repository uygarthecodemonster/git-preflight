"""Tests for the batch runner, on a tiny stand-in for the external dataset."""

from __future__ import annotations

import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from benchmark.creddata import (
    HELD_OUT,
    TUNING,
    CredData,
    CredDataError,
    LabelledFile,
    load_creddata,
)
from benchmark.external import (
    BATCH_TIMEOUT_SECONDS,
    TOOL_NAMES,
    WHOLE_DATASET,
    ExternalRun,
    ToolRun,
    load_findings,
    make_batches,
    merge_runs,
    run_external,
    save_findings,
    scan,
    source_commit,
)
from benchmark.tools import (
    PREFLIGHT_ALL,
    PREFLIGHT_BLOCKING,
    PREFLIGHT_WITH_TESTS,
    TIMEOUT_SECONDS,
    Location,
    ToolFailure,
    ToolResult,
    run_preflight_views,
    run_preflight_with_tests,
)
from benchmark.workspace import WorkspaceError, stage_copies
from tests import tokens
from tests.benchmark.test_creddata import row, write_dataset


def labelled(path: str, size: int) -> LabelledFile:
    return LabelledFile(path=path, repo=path.split("/")[1], size=size)


class TestMakeBatches:
    FILES = (labelled("data/r/a", 40), labelled("data/r/b", 40), labelled("data/r/c", 40))

    def test_consecutive_files_fill_a_batch(self) -> None:
        batches = make_batches(self.FILES, limit=100)
        assert [[file.path for file in batch] for batch in batches] == [
            ["data/r/a", "data/r/b"],
            ["data/r/c"],
        ]

    def test_everything_fits_in_one_batch(self) -> None:
        assert make_batches(self.FILES, limit=120) == [self.FILES]

    def test_a_file_over_the_limit_gets_its_own_batch(self) -> None:
        files = (labelled("data/r/a", 10), labelled("data/r/big", 500), labelled("data/r/c", 10))
        assert [len(batch) for batch in make_batches(files, limit=100)] == [1, 1, 1]

    def test_no_files(self) -> None:
        assert make_batches((), limit=100) == []


@pytest.fixture
def dataset(tmp_path: Path) -> CredData:
    token_line = f'KEY = "{tokens.github_token()}"'
    root = write_dataset(
        tmp_path / "CredData",
        {
            "aaaa0001": [
                row("data/aaaa0001/src/f1.py", 3, 3, "T", "Token"),
                row("data/aaaa0001/src/f2.py", 1, 1, "F", "Key"),
            ],
            "bbbb0002": [row("data/bbbb0002/_/f3.md", 2, 2, "X", "Password")],
        },
        {
            "data/aaaa0001/src/f1.py": f"# settings\r\nNAME = 1\r\n{token_line}\r\n",
            "data/aaaa0001/src/f2.py": "key = load()\n",
            "data/bbbb0002/_/f3.md": "# Notes\npassword: <your password>\n",
        },
    )
    return load_creddata(root)


class TestStageCopies:
    def test_files_are_staged_as_new_with_their_bytes_untouched(
        self, dataset: CredData, tmp_path: Path
    ) -> None:
        target = tmp_path / "staged"
        source = dataset.root / "data" / "aaaa0001" / "src" / "f1.py"
        stage_copies(target, [("data/aaaa0001/src/f1.py", source)])
        copy = target / "data" / "aaaa0001" / "src" / "f1.py"
        assert copy.read_bytes() == source.read_bytes()
        assert b"\r\n" in copy.read_bytes()
        (blocking, _) = run_preflight_views(target)
        assert blocking.locations == (Location("data/aaaa0001/src/f1.py", 3, 3),)

    def test_a_missing_source_is_a_workspace_error(self, tmp_path: Path) -> None:
        with pytest.raises(WorkspaceError, match="cannot set up"):
            stage_copies(tmp_path / "staged", [("a.py", tmp_path / "absent.py")])


def test_both_preflight_views_come_from_one_run(dataset: CredData, tmp_path: Path) -> None:
    target = tmp_path / "staged"
    stage_copies(
        target,
        [(file.path, dataset.root.joinpath(*file.path.split("/"))) for file in dataset.files],
    )
    blocking, everything = run_preflight_views(target)
    assert (blocking.name, everything.name) == (PREFLIGHT_BLOCKING, PREFLIGHT_ALL)
    assert set(blocking.locations) <= set(everything.locations)
    assert blocking.flagged_paths == ("data/aaaa0001/src/f1.py",)


def test_include_tests_also_checks_named_secrets_in_test_directories(tmp_path: Path) -> None:
    target = tmp_path / "staged"
    source = tmp_path / "settings.py"
    source.write_text(f'db_password = "{tokens.pseudo_random(20, seed="bench")}"\n')
    stage_copies(target, [("data/cccc0003/test/settings.py", source)])
    blocking, _ = run_preflight_views(target)
    with_tests = run_preflight_with_tests(target)
    assert blocking.locations == ()
    assert with_tests.name == PREFLIGHT_WITH_TESTS
    assert with_tests.command == "preflight check --format json --include-tests"
    assert with_tests.locations == (Location("data/cccc0003/test/settings.py", 1, 1),)


class TestRunExternal:
    def test_each_batch_is_staged_and_scanned(self, dataset: CredData) -> None:
        seen: list[list[str]] = []

        def scanner(repo: Path) -> list[ToolResult]:
            files = sorted(
                path.relative_to(repo).as_posix()
                for path in repo.rglob("*")
                if path.is_file() and ".git" not in path.parts
            )
            seen.append(files)
            found = tuple(Location.at(path, 1) for path in files)
            return [
                ToolResult(
                    "fake", version="1", command="fake scan", flagged_paths=(), locations=found
                )
            ]

        result = run_external(dataset, limit=1, scanner=scanner)
        assert result.batches == 3
        assert sorted(seen) == [[file.path] for file in dataset.files]
        (tool,) = result.ran
        assert tool.name == "fake"
        assert tool.version == "1"
        assert tool.locations == {Location.at(file.path, 1) for file in dataset.files}
        assert tool.failed_batches == 0

    def test_progress_is_reported_per_batch(self, dataset: CredData) -> None:
        steps: list[tuple[int, int]] = []
        run_external(
            dataset,
            limit=1,
            scanner=lambda repo: [],
            progress=lambda done, total: steps.append((done, total)),
        )
        assert steps == [(1, 3), (2, 3), (3, 3)]

    def test_parallel_batches_give_the_same_result(self, dataset: CredData) -> None:
        def scanner(repo: Path) -> list[ToolResult]:
            files = list(repo.rglob("*.py"))
            found = tuple(Location.at(path.relative_to(repo).as_posix(), 2) for path in files)
            return [ToolResult("fake", flagged_paths=(), locations=found)]

        serial = run_external(dataset, limit=1, scanner=scanner)
        parallel = run_external(dataset, limit=1, jobs=3, scanner=scanner)
        assert serial.tools == parallel.tools

    def test_a_tool_that_is_not_installed_is_skipped(self, dataset: CredData) -> None:
        result = run_external(
            dataset, scanner=lambda repo: [ToolResult("gitleaks", skipped="not installed")]
        )
        gitleaks = next(tool for tool in result.tools if tool.name == "gitleaks")
        assert not gitleaks.ran
        assert gitleaks.skipped == "not installed"
        assert gitleaks not in result.ran

    def test_a_batch_that_fails_is_counted_not_hidden(self, dataset: CredData) -> None:
        calls = iter(range(10))

        def scanner(repo: Path) -> list[ToolResult]:
            if next(calls) == 0:
                return [ToolResult("fake", skipped="failed: timed out")]
            return [ToolResult("fake", flagged_paths=(), locations=(Location.at("x", 1),))]

        result = run_external(dataset, limit=1, scanner=scanner)
        tool = next(tool for tool in result.tools if tool.name == "fake")
        assert tool.ran
        assert tool.failed_batches == 1
        assert tool.failure == "failed: timed out"

    def test_a_tool_that_fails_every_batch_did_not_run(self, dataset: CredData) -> None:
        result = run_external(
            dataset, limit=1, scanner=lambda repo: [ToolResult("fake", skipped="failed: boom")]
        )
        (tool,) = (tool for tool in result.tools if tool.name == "fake")
        assert tool == ToolRun("fake", skipped="failed: boom", failed_batches=3)

    def test_every_known_tool_has_an_entry_even_without_results(self, dataset: CredData) -> None:
        result = run_external(dataset, scanner=lambda repo: [])
        assert [tool.name for tool in result.tools] == list(TOOL_NAMES)
        assert result.ran == ()


class TestScan:
    def test_real_tools_on_the_stand_in(self, dataset: CredData) -> None:
        result = run_external(dataset)
        blocking = next(tool for tool in result.tools if tool.name == PREFLIGHT_BLOCKING)
        assert blocking.locations == {Location("data/aaaa0001/src/f1.py", 3, 3)}
        assert [tool.name for tool in result.tools] == list(TOOL_NAMES)

    def test_a_failing_tool_does_not_stop_the_others(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        limits: list[float] = []

        def broken(repo: Path, *, timeout: float) -> tuple[ToolResult, ToolResult]:
            limits.append(timeout)
            raise ToolFailure("boom")

        def gitleaks(repo: Path, *, timeout: float) -> ToolResult:
            limits.append(timeout)
            return ToolResult("gitleaks", flagged_paths=())

        def detect_secrets(repo: Path, *, timeout: float) -> ToolResult:
            limits.append(timeout)
            return ToolResult("detect-secrets", skipped="not installed")

        def with_tests(repo: Path, *, timeout: float) -> ToolResult:
            limits.append(timeout)
            return ToolResult(PREFLIGHT_WITH_TESTS, flagged_paths=())

        monkeypatch.setattr("benchmark.external.run_preflight_views", broken)
        monkeypatch.setattr("benchmark.external.run_preflight_with_tests", with_tests)
        monkeypatch.setattr("benchmark.external.run_gitleaks", gitleaks)
        monkeypatch.setattr("benchmark.external.run_detect_secrets", detect_secrets)
        results = scan(tmp_path)
        assert limits == [BATCH_TIMEOUT_SECONDS] * 4
        assert BATCH_TIMEOUT_SECONDS > TIMEOUT_SECONDS
        assert [(result.name, result.skipped) for result in results] == [
            (PREFLIGHT_BLOCKING, "failed: boom"),
            (PREFLIGHT_ALL, "failed: boom"),
            (PREFLIGHT_WITH_TESTS, None),
            ("gitleaks", None),
            ("detect-secrets", "not installed"),
        ]


class TestSavedFindings:
    RUN_TOOLS = (
        ToolRun(
            "alpha",
            version="1.0",
            command="alpha scan",
            locations=frozenset(
                {Location("data/aaaa0001/src/f1.py", 3, 3), Location("k.pem", 1, 9)}
            ),
            failed_batches=1,
            failure="failed: timed out",
        ),
        ToolRun("gitleaks", skipped="not installed"),
    )

    def test_round_trip(self, dataset: CredData, tmp_path: Path) -> None:
        run = ExternalRun(dataset, self.RUN_TOOLS, batches=7)
        target = tmp_path / "findings.json"
        save_findings(run, target)
        assert load_findings(dataset, target) == run

    def test_only_positions_are_saved(self, dataset: CredData, tmp_path: Path) -> None:
        target = tmp_path / "findings.json"
        save_findings(run_external(dataset), target)
        text = target.read_text(encoding="utf-8")
        assert '"data/aaaa0001/src/f1.py"' in text
        assert tokens.github_token() not in text

    def test_findings_of_other_labels_are_refused(self, dataset: CredData, tmp_path: Path) -> None:
        target = tmp_path / "findings.json"
        save_findings(ExternalRun(dataset, self.RUN_TOOLS, batches=1), target)
        other = CredData(dataset.root, dataset.files, 0, None, fingerprint="000000000000")
        with pytest.raises(CredDataError, match="was saved for labels"):
            load_findings(other, target)

    @pytest.mark.parametrize("content", ["not json", "{}", "[1, 2]"])
    def test_an_unreadable_file_is_an_error(
        self, dataset: CredData, tmp_path: Path, content: str
    ) -> None:
        target = tmp_path / "findings.json"
        target.write_text(content, encoding="utf-8")
        with pytest.raises(CredDataError, match="cannot read saved findings"):
            load_findings(dataset, target)

    def test_a_missing_file_is_an_error(self, dataset: CredData, tmp_path: Path) -> None:
        with pytest.raises(CredDataError, match="cannot read saved findings"):
            load_findings(dataset, tmp_path / "absent.json")


@pytest.fixture
def two_splits(tmp_path: Path) -> CredData:
    root = write_dataset(
        tmp_path / "CredData",
        {
            "aaaa0001": [row("data/aaaa0001/src/a.py", 1, 1, "T", "Key")],
            "dddd0004": [row("data/dddd0004/src/d.py", 1, 1, "T", "Key")],
        },
        {"data/aaaa0001/src/a.py": "x = 1\n", "data/dddd0004/src/d.py": "x = 1\n"},
    )
    return load_creddata(root)


def _everything(repo: Path) -> list[ToolResult]:
    files = [
        path.relative_to(repo).as_posix() for path in repo.rglob("*.py") if ".git" not in path.parts
    ]
    found = tuple(Location.at(path, 1) for path in files)
    return [ToolResult("fake", version="1", command="fake", flagged_paths=(), locations=found)]


class TestSplits:
    def test_a_split_run_stages_and_scores_that_split_only(self, two_splits: CredData) -> None:
        run = run_external(two_splits, scanner=_everything, split=HELD_OUT)
        assert run.split == HELD_OUT
        assert [file.repo for file in run.dataset.files] == ["dddd0004"]
        (tool,) = (tool for tool in run.tools if tool.name == "fake")
        assert tool.locations == {Location("data/dddd0004/src/d.py", 1, 1)}

    def test_the_split_survives_saving(self, two_splits: CredData, tmp_path: Path) -> None:
        run = run_external(two_splits, scanner=_everything, split=TUNING)
        target = tmp_path / "tuning.json"
        save_findings(run, target)
        loaded = load_findings(two_splits, target)
        assert loaded == run
        assert [file.repo for file in loaded.dataset.files] == ["aaaa0001"]

    def test_findings_saved_without_a_split_cover_the_whole_dataset(
        self, two_splits: CredData, tmp_path: Path
    ) -> None:
        target = tmp_path / "all.json"
        save_findings(ExternalRun(two_splits, (), batches=1), target)
        document = target.read_text(encoding="utf-8").replace('"split": null,', "")
        target.write_text(document, encoding="utf-8")
        assert load_findings(two_splits, target).dataset == two_splits

    def test_one_run_of_each_split_merge_into_the_whole_dataset(self, two_splits: CredData) -> None:
        runs = [run_external(two_splits, scanner=_everything, split=s) for s in (HELD_OUT, TUNING)]
        merged = merge_runs(two_splits, runs)
        whole = run_external(two_splits, scanner=_everything)
        assert merged.split is None
        assert merged.dataset == two_splits
        assert merged.batches == 2
        assert merged.tools == whole.tools

    def test_the_commit_of_each_run_is_saved_and_merged(
        self, two_splits: CredData, tmp_path: Path
    ) -> None:
        runs = []
        for split, commit in ((TUNING, "aaa1111"), (HELD_OUT, "bbb2222")):
            run = run_external(two_splits, scanner=_everything, split=split, commit=commit)
            target = tmp_path / f"{split}.json"
            save_findings(run, target)
            runs.append(load_findings(two_splits, target))
        assert [run.commits for run in runs] == [
            (("tuning", "aaa1111"),),
            (("held-out", "bbb2222"),),
        ]
        merged = merge_runs(two_splits, runs)
        assert dict(merged.commits) == {"tuning": "aaa1111", "held-out": "bbb2222"}

    def test_a_run_of_everything_records_its_commit_as_such(self, two_splits: CredData) -> None:
        run = run_external(two_splits, scanner=_everything, commit="ccc3333")
        assert run.commits == ((WHOLE_DATASET, "ccc3333"),)
        assert run_external(two_splits, scanner=_everything).commits == ()

    def test_findings_saved_before_commits_were_recorded_still_load(
        self, two_splits: CredData, tmp_path: Path
    ) -> None:
        run = run_external(two_splits, scanner=_everything, split=TUNING, commit="aaa1111")
        target = tmp_path / "tuning.json"
        save_findings(run, target)
        document = target.read_text(encoding="utf-8")
        target.write_text(document.replace('"commits": {\n  "tuning": "aaa1111"\n },', ""), "utf-8")
        assert load_findings(two_splits, target) == replace(run, commits=())

    def test_a_tool_missing_from_one_split_did_not_run(self, two_splits: CredData) -> None:
        held_out = run_external(two_splits, scanner=_everything, split=HELD_OUT)
        tuning = run_external(two_splits, scanner=lambda repo: [], split=TUNING)
        merged = merge_runs(two_splits, [held_out, tuning])
        (tool,) = (tool for tool in merged.tools if tool.name == "fake")
        assert tool == ToolRun("fake", skipped="not run on every split")

    def test_failures_add_up(self, two_splits: CredData) -> None:
        failing = ToolRun("fake", version="1", command="fake", failed_batches=1, failure="x")
        runs = [
            ExternalRun(two_splits.only(split), (failing,), batches=3, split=split)
            for split in (TUNING, HELD_OUT)
        ]
        (tool,) = merge_runs(two_splits, runs).tools
        assert (tool.failed_batches, tool.failure) == (2, "x")

    @pytest.mark.parametrize(
        "splits", [(TUNING,), (TUNING, TUNING), (None, HELD_OUT), (TUNING, HELD_OUT, None)]
    )
    def test_merging_needs_one_run_of_each_split(
        self, two_splits: CredData, splits: tuple[str | None, ...]
    ) -> None:
        runs = [ExternalRun(two_splits, (), batches=1, split=split) for split in splits]
        with pytest.raises(CredDataError, match="merging needs one run of each split"):
            merge_runs(two_splits, runs)


class TestSourceCommit:
    def _git(self, root: Path, *arguments: str) -> str:
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
        command = ["git", "-C", str(root), *identity, *arguments]
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()

    def test_names_the_commit_and_any_uncommitted_change(self, tmp_path: Path) -> None:
        self._git(tmp_path, "init", "-q")
        (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
        self._git(tmp_path, "add", "a.txt")
        self._git(tmp_path, "commit", "-q", "-m", "one")
        head = self._git(tmp_path, "rev-parse", "--short=7", "HEAD")
        assert source_commit(tmp_path) == head
        (tmp_path / "untracked.txt").write_text("x\n", encoding="utf-8")
        assert source_commit(tmp_path) == head
        (tmp_path / "a.txt").write_text("two\n", encoding="utf-8")
        assert source_commit(tmp_path) == f"{head} with uncommitted changes"

    def test_outside_a_repository_there_is_none(self, tmp_path: Path) -> None:
        assert source_commit(tmp_path / "absent") is None
