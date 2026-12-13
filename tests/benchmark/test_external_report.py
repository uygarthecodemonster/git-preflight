"""Tests for the CredData results document and its command line."""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmark import __main__ as cli
from benchmark.creddata import CredData, LabelledFile, Span, split_of
from benchmark.external import WHOLE_DATASET, ExternalRun, ToolRun
from benchmark.external_report import (
    CATEGORY_MINIMUM,
    category_table,
    comparison_table,
    file_table,
    largest_repository,
    line_table,
    location_table,
    remainder_table,
    render_external,
    split_table,
)
from benchmark.tools import PREFLIGHT_ALL, PREFLIGHT_BLOCKING, PREFLIGHT_WITH_TESTS, Location
from tests import tokens
from tests.benchmark.test_creddata import row, write_dataset

SOURCE = LabelledFile(
    path="data/aaaa0001/src/a.py",
    repo="aaaa0001",
    size=10,
    secrets=(Span(3, 3, ("Password",)), Span(8, 8, ("Token",))),
    others=(Span(20, 20, ("Key",)),),
)
CLEAN = LabelledFile(
    path="data/bbbb0002/src/b.go", repo="bbbb0002", size=10, others=(Span(5, 5, ("Key",)),)
)
DATASET = CredData(
    root=Path("unused"),
    files=(SOURCE, CLEAN),
    missing_files=2,
    revision="0123456789abcdef",
    fingerprint="feedfacecafe",
)
ALPHA = ToolRun(
    "alpha",
    version="1.2.3",
    command="alpha scan",
    locations=frozenset(
        {Location.at(SOURCE.path, 3), Location.at(SOURCE.path, 20), Location.at(CLEAN.path, 9)}
    ),
)
BETA = ToolRun("beta", version="2.0", command="beta scan", failed_batches=1, failure="failed: x")
MISSING = ToolRun("gitleaks", skipped="not installed (https://example.com)")
RUN = ExternalRun(DATASET, (ALPHA, BETA, MISSING), batches=4)


def test_file_table_scores_whole_files() -> None:
    assert file_table(RUN).splitlines()[2:] == [
        "| alpha | 50.0% | 100.0% | 66.7% | 100.0% | 1 | 1 | 0 | 0 |",
        "| beta | n/a | 0.0% | n/a | 0.0% | 0 | 0 | 1 | 1 |",
    ]


def test_line_table_separates_labelled_and_unlabelled_reports() -> None:
    assert line_table(RUN).splitlines()[2:] == [
        "| alpha | 33.3% | 50.0% | 50.0% | 40.0% | 1 | 1 | 1 | 1 | 1 |",
        "| beta | n/a | n/a | 0.0% | n/a | 0 | 2 | 0 | 0 | 0 |",
    ]


def test_split_table_has_a_row_per_split_and_tool() -> None:
    rows = split_table(RUN).splitlines()[2:]
    assert [row.split(" | ")[0:2] for row in rows] == [
        ["| tuning", "alpha"],
        ["| tuning", "beta"],
        ["| held-out", "alpha"],
        ["| held-out", "beta"],
    ]
    found = dict.fromkeys(("tuning", "held-out"), 0)
    found[split_of(SOURCE.repo)] += 1
    for line in rows:
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if cells[1] == "alpha":
            assert int(cells[6]) == found[cells[0]]


def test_largest_repository_is_the_one_with_most_labelled_credentials() -> None:
    assert largest_repository(DATASET) == ("aaaa0001", 2)
    tie = CredData(Path("unused"), (CLEAN,), 0, None, "x")
    assert largest_repository(tie) == ("bbbb0002", 0)


def test_remainder_table_leaves_the_largest_repository_out() -> None:
    other = LabelledFile(
        path="data/bbbb0002/src/c.go", repo="bbbb0002", size=1, secrets=(Span(4, 4, ("Key",)),)
    )
    tool = ToolRun("alpha", locations=ALPHA.locations | {Location.at(other.path, 4)})
    run = ExternalRun(CredData(Path("unused"), (SOURCE, CLEAN, other), 0, None, "x"), (tool,), 1)
    assert remainder_table(run).splitlines()[2:] == [
        "| alpha | 50.0% | 100.0% | 100.0% | 66.7% | 1 | 0 | 1 | 0 | 1 |"
    ]


def test_location_table_separates_test_directories() -> None:
    in_tests = LabelledFile(
        path="data/aaaa0001/test/t.py", repo="aaaa0001", size=1, secrets=(Span(1, 1, ("Key",)),)
    )
    run = ExternalRun(
        CredData(Path("unused"), (SOURCE, in_tests), 0, None, "x"), (ALPHA,), batches=1
    )
    rows = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in location_table(run).splitlines()[2:]
    ]
    assert [row[:2] for row in rows] == [["test directories", "alpha"], ["elsewhere", "alpha"]]
    assert [(row[6], row[7]) for row in rows] == [("0", "1"), ("1", "1")]


def test_small_categories_are_left_out() -> None:
    assert category_table(RUN).splitlines()[2:] == []
    many = tuple(Span(line, line, ("Password",)) for line in range(1, CATEGORY_MINIMUM + 1))
    big = LabelledFile(path="data/aaaa0001/src/big.py", repo="aaaa0001", size=1, secrets=many)
    hits = frozenset(Location.at(big.path, line) for line in range(1, 26))
    run = ExternalRun(
        CredData(Path("unused"), (big, SOURCE), 0, None, "x"),
        (ToolRun("alpha", locations=hits),),
        batches=1,
    )
    assert category_table(run).splitlines()[2:] == [
        f"| Password | {CATEGORY_MINIMUM + 1} | 24.8% |"
    ]


class TestComparison:
    TRAIN = LabelledFile("data/aaaa0001/src/t.py", "aaaa0001", 10, secrets=(Span(1, 1),))
    HELD = LabelledFile("data/dddd0004/src/h.py", "dddd0004", 10, secrets=(Span(1, 1),))
    FILES = CredData(Path("unused"), (TRAIN, HELD), 0, None, "feedfacecafe")

    @classmethod
    def tool(cls, name: str, *lines: tuple[str, int]) -> ToolRun:
        found = frozenset(Location.at(path, line) for path, line in lines)
        return ToolRun(name, version="1", command="x", locations=found)

    def runs(self) -> tuple[ExternalRun, ExternalRun]:
        before = ExternalRun(
            self.FILES,
            (
                self.tool(PREFLIGHT_BLOCKING, (self.TRAIN.path, 1), (self.TRAIN.path, 5)),
                self.tool(PREFLIGHT_ALL, (self.TRAIN.path, 1)),
                self.tool("gitleaks", (self.HELD.path, 1)),
            ),
            batches=2,
        )
        after = ExternalRun(
            self.FILES,
            (
                self.tool(PREFLIGHT_BLOCKING, (self.TRAIN.path, 1), (self.HELD.path, 1)),
                self.tool(PREFLIGHT_ALL, (self.TRAIN.path, 1), (self.HELD.path, 1)),
                self.tool(PREFLIGHT_WITH_TESTS, (self.HELD.path, 9)),
                self.tool("gitleaks", (self.HELD.path, 1), (self.HELD.path, 4)),
            ),
            batches=2,
        )
        return after, before

    def test_each_split_is_compared_with_its_own_before(self) -> None:
        after, before = self.runs()
        lines = comparison_table(after, before).splitlines()
        assert lines[0] == (
            "| Tool | Measure, by line | Before tuning | After, training split (seen during "
            "tuning) | After, held-out split |"
        )
        blocking = [line for line in lines if line.startswith(f"| {PREFLIGHT_BLOCKING} |")]
        assert blocking == [
            f"| {PREFLIGHT_BLOCKING} | Precision on the tuning split | 50.0% | 100.0% | - |",
            f"| {PREFLIGHT_BLOCKING} | Precision on the held-out split | n/a | - | **100.0%** |",
            f"| {PREFLIGHT_BLOCKING} | Recall on the tuning split | 100.0% | 100.0% | - |",
            f"| {PREFLIGHT_BLOCKING} | Recall on the held-out split | 0.0% | - | **100.0%** |",
        ]

    def test_a_tool_that_did_not_exist_before_is_not_measured(self) -> None:
        after, before = self.runs()
        rows = [
            line for line in comparison_table(after, before).splitlines() if "--include" in line
        ]
        assert len(rows) == 4
        assert all("| not measured |" in row for row in rows)
        assert "gitleaks" not in comparison_table(after, before)

    def test_the_held_out_commit_is_named_when_recorded(self) -> None:
        after, before = self.runs()
        assert "after the last change, and its result" in render_external(after, before)
        recorded = ExternalRun(
            after.dataset,
            after.tools,
            after.batches,
            commits=(("tuning", "aaa1111"), ("held-out", "bbb2222")),
        )
        text = render_external(recorded, before)
        assert "after the last change, at commit `bbb2222`, and its result" in text
        assert "A change made to the rules after the commit a run names is not in" in text
        assert "the tuning split at `aaa1111`, the held-out split at `bbb2222`." in text

    def test_the_section_comes_first_and_quotes_the_held_out_split(self) -> None:
        after, before = self.runs()
        text = render_external(after, before)
        assert text.index("## Before and after tuning") < text.index("## By file")
        assert "**The held-out figures are the ones to quote.**" in text
        assert "For comparison, gitleaks on the held-out split: precision 50.0%" in text
        assert "## Before and after tuning" not in render_external(after)


class TestDocument:
    TEXT = render_external(RUN)

    def test_names_the_dataset_and_cites_it(self) -> None:
        assert "revision: `0123456789abcdef`, label fingerprint `feedfacecafe`" in self.TEXT
        assert "https://github.com/Samsung/CredData" in self.TEXT
        assert "2 labelled files: 1 with at least one line labelled as a credential" in self.TEXT
        assert "2 labelled credentials" in self.TEXT
        assert "One repository alone holds 2 of them (100.0%)." in self.TEXT
        assert "## Without the largest repository" in self.TEXT
        assert "2 files named in the labels were not on disk" in self.TEXT

    def test_the_commit_is_named_only_when_recorded(self) -> None:
        assert "Measured at" not in self.TEXT
        whole = ExternalRun(
            RUN.dataset, RUN.tools, RUN.batches, commits=((WHOLE_DATASET, "abc1234"),)
        )
        assert "- Measured at commit `abc1234` of this repository." in render_external(whole)
        split = ExternalRun(RUN.dataset, RUN.tools, RUN.batches, "tuning", (("tuning", "abc1234"),))
        assert "Measured at commit `abc1234` (the tuning split)" in render_external(split)

    def test_every_tool_has_a_status(self) -> None:
        assert "| alpha | 1.2.3 | `alpha scan` | ran |" in self.TEXT
        assert "| beta | 2.0 | `beta scan` | ran, but failed on 1 of 4 batches |" in self.TEXT
        assert "| gitleaks | - | - | skipped: not installed (https://example.com) |" in self.TEXT

    def test_skipped_tools_have_no_result_rows(self) -> None:
        assert "| gitleaks |" not in self.TEXT.split("## By file")[1]

    def test_no_dataset_path_or_content_is_in_the_document(self) -> None:
        assert SOURCE.path not in self.TEXT
        assert "data/" not in self.TEXT

    def test_no_tool_ran(self) -> None:
        text = render_external(ExternalRun(DATASET, (MISSING,), batches=4))
        assert "## By file" not in text
        assert "skipped: not installed" in text

    def test_ends_with_one_newline(self) -> None:
        assert self.TEXT.endswith("\n")
        assert not self.TEXT.endswith("\n\n")


class TestCommandLine:
    @pytest.fixture
    def results(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
        target = tmp_path / "RESULTS-CREDDATA.md"
        monkeypatch.setattr(cli, "CREDDATA_RESULTS_PATH", target)
        return target

    @pytest.fixture
    def dataset(self, tmp_path: Path) -> Path:
        return write_dataset(
            tmp_path / "CredData",
            {"aaaa0001": [row("data/aaaa0001/src/f1.py", 2, 2, "T", "Token")]},
            {"data/aaaa0001/src/f1.py": f'NAME = 1\nKEY = "{tokens.github_token()}"\n'},
        )

    def test_runs_the_tools_and_prints_line_scores(
        self, dataset: Path, results: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.main(["--creddata", str(dataset)]) == 0
        output = capsys.readouterr().out
        assert "batch 1 of 1" in output
        assert "CredData: 1 labelled credentials" in output
        assert "100.0%" in output
        assert not results.exists()

    def test_write_creates_the_results_file(self, dataset: Path, results: Path) -> None:
        assert cli.main(["--creddata", str(dataset), "--write", "--jobs", "2"]) == 0
        text = results.read_text(encoding="utf-8")
        assert text.startswith("# Results on CredData")
        assert tokens.github_token() not in text

    def test_findings_are_saved_once_and_reused(
        self,
        dataset: Path,
        results: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        saved = tmp_path / "findings.json"
        assert cli.main(["--creddata", str(dataset), "--findings", str(saved), "--write"]) == 0
        first = results.read_text(encoding="utf-8")
        assert saved.is_file()
        assert "Saved findings to" in " ".join(capsys.readouterr().out.split())

        def no_second_run(*args: object, **options: object) -> None:
            raise AssertionError("the tools must not run again")

        monkeypatch.setattr(cli, "run_external", no_second_run)
        assert cli.main(["--creddata", str(dataset), "--findings", str(saved), "--write"]) == 0
        assert results.read_text(encoding="utf-8") == first
        assert "Read saved findings from" in " ".join(capsys.readouterr().out.split())

    def test_a_directory_that_is_not_the_dataset_is_an_error(
        self, tmp_path: Path, results: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.main(["--creddata", str(tmp_path)]) == 2
        assert "benchmark: error:" in capsys.readouterr().out
        assert not results.exists()

    @pytest.fixture
    def two_splits(self, tmp_path: Path) -> Path:
        line = f'KEY = "{tokens.github_token()}"\n'
        return write_dataset(
            tmp_path / "Split",
            {
                "aaaa0001": [row("data/aaaa0001/src/a.py", 1, 1, "T", "Token")],
                "dddd0004": [row("data/dddd0004/src/d.py", 1, 1, "T", "Token")],
            },
            {"data/aaaa0001/src/a.py": line, "data/dddd0004/src/d.py": line},
        )

    def test_split_runs_are_saved_and_merged(
        self,
        two_splits: Path,
        results: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        tuning, held_out = tmp_path / "tuning.json", tmp_path / "held-out.json"
        base = ["--creddata", str(two_splits)]
        monkeypatch.setattr(cli, "source_commit", lambda: "abc1234")
        assert cli.main([*base, "--split", "tuning", "--findings", str(tuning), "--write"]) == 0
        output = " ".join(capsys.readouterr().out.split())
        assert "1 labelled credentials, tuning split only" in output
        assert "Only the tuning split was run." in results.read_text(encoding="utf-8")
        assert cli.main([*base, "--split", "held-out", "--findings", str(held_out)]) == 0
        capsys.readouterr()

        def no_run(*args: object, **options: object) -> None:
            raise AssertionError("the tools must not run again")

        monkeypatch.setattr(cli, "run_external", no_run)
        both = [*base, "--findings", str(tuning), "--findings", str(held_out), "--write"]
        assert cli.main(both) == 0
        assert "CredData: 2 labelled credentials" in " ".join(capsys.readouterr().out.split())
        written = results.read_text(encoding="utf-8")
        assert "split was run" not in written
        assert "the tuning split at `abc1234`, the held-out split at `abc1234`." in written

    def test_saved_findings_of_another_split_are_refused(
        self, two_splits: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        saved = tmp_path / "tuning.json"
        base = ["--creddata", str(two_splits), "--findings", str(saved)]
        assert cli.main([*base, "--split", "tuning"]) == 0
        assert cli.main([*base, "--split", "held-out"]) == 2
        assert "not a run of the held-out split" in capsys.readouterr().out

    def test_merging_needs_every_file(
        self, two_splits: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        files = ["--findings", str(tmp_path / "a.json"), "--findings", str(tmp_path / "b.json")]
        assert cli.main(["--creddata", str(two_splits), *files]) == 2
        assert "every --findings file must exist" in capsys.readouterr().out

    def test_before_findings_add_the_comparison(
        self, dataset: Path, results: Path, tmp_path: Path
    ) -> None:
        saved = tmp_path / "findings.json"
        assert cli.main(["--creddata", str(dataset), "--findings", str(saved)]) == 0
        base = ["--creddata", str(dataset), "--findings", str(saved)]
        assert cli.main([*base, "--before", str(saved), "--write"]) == 0
        assert "## Before and after tuning" in results.read_text(encoding="utf-8")

    def test_before_needs_the_whole_dataset(
        self, two_splits: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        saved = tmp_path / "tuning.json"
        base = ["--creddata", str(two_splits), "--findings", str(saved), "--split", "tuning"]
        assert cli.main(base) == 0
        assert cli.main([*base, "--before", str(saved)]) == 2
        assert "--before compares runs on the whole dataset" in capsys.readouterr().out

    def test_before_needs_saved_findings_of_every_split(
        self, two_splits: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        tuning, whole = tmp_path / "tuning.json", tmp_path / "whole.json"
        assert (
            cli.main(
                ["--creddata", str(two_splits), "--findings", str(tuning), "--split", "tuning"]
            )
            == 0
        )
        assert cli.main(["--creddata", str(two_splits), "--findings", str(whole)]) == 0
        capsys.readouterr()
        options = ["--creddata", str(two_splits), "--before", str(whole), "--findings", str(tuning)]
        assert cli.main(options) == 2
        assert "cover only the tuning split" in " ".join(capsys.readouterr().out.split())

    def test_failed_and_skipped_tools_are_named(
        self, monkeypatch: pytest.MonkeyPatch, dataset: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(cli, "run_external", lambda dataset, **options: RUN)
        assert cli.main(["--creddata", str(dataset)]) == 0
        output = " ".join(capsys.readouterr().out.split())
        assert "Skipped gitleaks: not installed" in output
        assert "beta failed on 1 of 4 batches: failed: x" in output
