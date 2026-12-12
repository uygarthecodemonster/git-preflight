"""Tests for the benchmark runner and its Markdown report."""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmark import __main__ as cli
from benchmark.dataset import Case, DatasetError, Label, fingerprint
from benchmark.report import percent, render_markdown, summary_table
from benchmark.runner import Benchmark, Outcome, run_benchmark
from benchmark.scoring import score
from benchmark.tools import ToolFailure, ToolResult

CASES = (
    Case("found", Label.SECRET, "provider-token", "a.py", "A found secret.", "x\n"),
    Case("missed", Label.SECRET, "credential-assignment", "b.py", "A missed secret.", "x\n"),
    Case("alarm", Label.BENIGN, "lockfile-hash", "yarn.lock", "A false alarm.", "x\n"),
    Case("quiet", Label.BENIGN, "placeholder", "c.md", "Left alone.", "x\n"),
)


def outcome(name: str, flagged: set[str]) -> Outcome:
    result = ToolResult(name, version="1.2.3", command=f"{name} scan", flagged_paths=())
    return Outcome(result, frozenset(flagged), score(CASES, flagged))


SKIPPED = Outcome(ToolResult("gitleaks", skipped="not installed (https://example.com)"))
BENCHMARK = Benchmark(CASES, (outcome("alpha", {"found", "alarm"}), SKIPPED))


class TestRunBenchmark:
    def test_maps_paths_to_cases_and_scores_them(self) -> None:
        def runner(repo: Path) -> ToolResult:
            assert (repo / "c001" / "a.py").read_text(encoding="utf-8") == "x\n"
            return ToolResult("fake", flagged_paths=("c001/a.py", "c003\\yarn.lock"))

        benchmark = run_benchmark(CASES, [("fake", runner)])
        (result,) = benchmark.ran
        assert result.flagged == {"found", "alarm"}
        assert result.score == score(CASES, {"found", "alarm"})
        assert benchmark.skipped == ()

    def test_skipped_and_failed_tools_have_no_score(self) -> None:
        def missing(repo: Path) -> ToolResult:
            return ToolResult("missing", skipped="not installed")

        def broken(repo: Path) -> ToolResult:
            raise ToolFailure("boom")

        benchmark = run_benchmark(CASES, [("missing", missing), ("broken", broken)])
        assert benchmark.ran == ()
        assert [(item.name, item.result.skipped) for item in benchmark.skipped] == [
            ("missing", "not installed"),
            ("broken", "failed: boom"),
        ]

    def test_the_repository_is_removed_afterwards(self) -> None:
        seen: list[Path] = []

        def runner(repo: Path) -> ToolResult:
            seen.append(repo)
            return ToolResult("fake", flagged_paths=())

        run_benchmark(CASES, [("fake", runner)])
        assert not (seen[0] / "c001" / "a.py").exists()


class TestMarkdown:
    def test_percent(self) -> None:
        assert percent(0.9361) == "93.6%"
        assert percent(1.0) == "100.0%"
        assert percent(None) == "n/a"

    def test_summary_table_has_one_row_per_tool_that_ran(self) -> None:
        assert summary_table(BENCHMARK).splitlines() == [
            "| Tool | Precision | Recall | F1 | False positive rate | TP | FP | FN | TN |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            "| alpha | 50.0% | 50.0% | 50.0% | 50.0% | 1 | 1 | 1 | 1 |",
        ]

    def test_setup_names_the_dataset_and_every_tool(self) -> None:
        text = render_markdown(BENCHMARK)
        assert (
            f"4 cases, 2 with a secret and 2 benign (fingerprint `{fingerprint(list(CASES))}`)"
            in text
        )
        assert "| alpha | 1.2.3 | `alpha scan` | ran |" in text
        assert "| gitleaks | - | not run | skipped: not installed (https://example.com) |" in text

    def test_skipped_tools_get_no_result_rows(self) -> None:
        text = render_markdown(BENCHMARK)
        assert "### gitleaks" not in text
        assert "| gitleaks |" not in text.split("## Summary")[1]

    def test_categories_are_broken_down_per_label(self) -> None:
        text = render_markdown(BENCHMARK)
        assert "| provider-token | 1 | 1 |" in text
        assert "| credential-assignment | 1 | 0 |" in text
        assert "| lockfile-hash | 1 | 1 |" in text
        assert "| placeholder | 1 | 0 |" in text

    def test_every_miss_and_false_alarm_is_listed(self) -> None:
        text = render_markdown(BENCHMARK)
        assert "Secrets missed (1):\n\n- `missed` (credential-assignment): A missed secret." in text
        assert "Benign cases flagged (1):\n\n- `alarm` (lockfile-hash): A false alarm." in text

    def test_a_perfect_tool_lists_none(self) -> None:
        text = render_markdown(Benchmark(CASES, (outcome("alpha", {"found", "missed"}),)))
        assert "Secrets missed (0):\n\n- None." in text
        assert "Benign cases flagged (0):\n\n- None." in text

    def test_no_tool_ran(self) -> None:
        text = render_markdown(Benchmark(CASES, (SKIPPED,)))
        assert "## Summary" not in text
        assert "skipped: not installed" in text

    def test_ends_with_one_newline(self) -> None:
        text = render_markdown(BENCHMARK)
        assert text.endswith("\n")
        assert not text.endswith("\n\n")


class TestCommandLine:
    @pytest.fixture
    def fake_run(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
        monkeypatch.setattr(cli, "run_benchmark", lambda cases: BENCHMARK)
        target = tmp_path / "RESULTS.md"
        monkeypatch.setattr(cli, "RESULTS_PATH", target)
        return target

    def test_prints_a_summary_and_writes_nothing_by_default(
        self, fake_run: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.main([]) == 0
        output = capsys.readouterr().out
        assert "alpha" in output
        assert "Skipped gitleaks: not installed" in output
        assert not fake_run.exists()

    def test_write_updates_the_results_file(self, fake_run: Path) -> None:
        assert cli.main(["--write"]) == 0
        assert fake_run.read_bytes() == render_markdown(BENCHMARK).encode("utf-8")

    def test_a_broken_dataset_is_an_error(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        def broken() -> list[Case]:
            raise DatasetError("cases.toml: duplicate case id 'x'")

        monkeypatch.setattr(cli, "load_cases", broken)
        assert cli.main([]) == 2
        assert "benchmark: error: cases.toml: duplicate case id 'x'" in capsys.readouterr().out
