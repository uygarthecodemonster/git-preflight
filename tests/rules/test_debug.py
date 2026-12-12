"""Tests for the debug leftover rules."""

from __future__ import annotations

import pytest

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.rules import Rule, RuleContext
from preflight.rules.debug import DebuggerRule
from tests.helpers import added_file, binary_file, modified_file


def _run(rule: Rule, file: DiffFile) -> list[Finding]:
    return list(rule.check_file(file, RuleContext(files=(file,))))


class TestDebuggerRule:
    @pytest.mark.parametrize(
        ("path", "line", "call"),
        [
            ("app.py", "    breakpoint()", "breakpoint"),
            ("app.py", "import pdb; pdb.set_trace()", "import pdb"),
            ("app.py", "    pdb.set_trace()", "pdb.set_trace"),
            ("app.py", "    ipdb.set_trace()", "ipdb.set_trace"),
            ("app.py", "from ipdb import set_trace", "from ipdb import"),
            ("app.py", "import pudb", "import pudb"),
            ("web/app.js", "  debugger;", "debugger"),
            ("web/app.ts", "debugger", "debugger"),
            ("web/App.tsx", "if (x) { debugger; }", "debugger"),
            ("web/App.vue", "    debugger", "debugger"),
            ("app.rb", "  binding.pry", "binding.pry"),
            ("app.rb", "byebug", "byebug"),
            ("main.go", "\truntime.Breakpoint()", "runtime.Breakpoint"),
            ("index.php", "xdebug_break();", "xdebug_break"),
            ("APP.PY", "breakpoint()", "breakpoint"),
        ],
    )
    def test_flagged(self, path: str, line: str, call: str) -> None:
        (finding,) = _run(DebuggerRule(), added_file(path, [line]))
        assert finding.rule_id == "PF004"
        assert finding.severity is Severity.ERROR
        assert finding.line == 1
        assert finding.message == f"Debugger statement '{call}'"
        assert finding.snippet == line.strip()

    @pytest.mark.parametrize(
        ("path", "line"),
        [
            ("app.py", "# breakpoint()"),
            ("app.py", "self.breakpoint()"),
            ("app.py", "set_breakpoint(line)"),
            ("app.py", "import pdbx"),
            ("app.py", "debugger = Debugger()"),
            ("web/app.js", "// debugger;"),
            ("web/app.js", "const debuggerEnabled = true;"),
            ("web/app.js", "attachDebugger(debugger_port)"),
            ("web/app.js", " * debugger"),
            ("app.rb", "# binding.pry"),
            ("main.go", "// runtime.Breakpoint()"),
            ("notes.md", "Call breakpoint() to stop."),
            ("debugger", "debugger"),
        ],
    )
    def test_not_flagged(self, path: str, line: str) -> None:
        assert _run(DebuggerRule(), added_file(path, [line])) == []

    def test_only_added_lines_are_checked(self) -> None:
        file = modified_file("app.py", context=["breakpoint()"], removed=["pdb.set_trace()"])
        assert _run(DebuggerRule(), file) == []

    def test_binary_files_are_skipped(self) -> None:
        assert _run(DebuggerRule(), binary_file("app.py")) == []

    def test_one_finding_per_line(self) -> None:
        file = added_file("app.py", ["import pdb; pdb.set_trace(); breakpoint()"])
        assert len(_run(DebuggerRule(), file)) == 1
