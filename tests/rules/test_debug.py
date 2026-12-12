"""Tests for the debug leftover rules."""

from __future__ import annotations

import pytest

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.rules import Rule, RuleContext
from preflight.rules.debug import DebuggerRule, DebugPrintRule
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


class TestDebugPrintRule:
    @pytest.mark.parametrize(
        ("path", "line", "call"),
        [
            ("app.py", "    print(user)", "print"),
            ("app.py", "print (user)", "print"),
            ("app.py", "pprint(user)", "pprint"),
            ("web/app.js", "console.log('here', value);", "console.log"),
            ("web/app.ts", "  console.debug(value)", "console.debug"),
            ("web/App.jsx", "console.table(rows)", "console.table"),
            ("main.go", '\tfmt.Println("here")', "fmt.Println"),
            ("main.go", '\tfmt.Printf("%v", x)', "fmt.Printf"),
            ("Main.java", 'System.out.println("here");', "System.out.println"),
            ("Main.java", "e.printStackTrace();", ".printStackTrace"),
            ("Main.kt", "println(value)", "println"),
            ("main.rs", "dbg!(value);", "dbg!"),
            ("main.rs", 'println!("{}", value);', "println!"),
            ("app.rb", "  puts value", "puts"),
            ("index.php", "var_dump($user);", "var_dump"),
            ("index.php", "dd($user);", "dd"),
            ("Program.cs", "Console.WriteLine(value);", "Console.WriteLine"),
            ("App.swift", "debugPrint(value)", "debugPrint"),
            ("main.dart", "print(value);", "print"),
        ],
    )
    def test_flagged(self, path: str, line: str, call: str) -> None:
        (finding,) = _run(DebugPrintRule(), added_file(path, [line]))
        assert finding.rule_id == "PF005"
        assert finding.severity is Severity.WARNING
        assert finding.message == f"Debug output '{call}'"

    @pytest.mark.parametrize(
        ("path", "line"),
        [
            ("app.py", "# print(user)"),
            ("app.py", "logger.print(user)"),
            ("app.py", "blueprint(user)"),
            ("app.py", "printer = Printer()"),
            ("app.py", "footprint (x)"),
            ("web/app.js", "console.error(err);"),
            ("web/app.js", "console.warn(err);"),
            ("web/app.js", "// console.log(value)"),
            ("web/app.js", "myconsole.logger(value)"),
            ("main.go", 'fmt.Sprintf("%v", x)'),
            ("main.go", "fmt.Fprintln(w, x)"),
            ("Main.java", "logger.info(value);"),
            ("main.rs", "// dbg!(value);"),
            ("main.rs", 'format!("{}", value);'),
            ("index.php", "$this->dump($user);"),
            ("index.php", "add($user);"),
            ("app.rb", "outputs value"),
            ("notes.txt", "print(user)"),
            ("Makefile", "print(user)"),
        ],
    )
    def test_not_flagged(self, path: str, line: str) -> None:
        assert _run(DebugPrintRule(), added_file(path, [line])) == []

    def test_only_added_lines_are_checked(self) -> None:
        file = modified_file("app.py", context=["print(a)"], removed=["print(b)"], added=["x = 1"])
        assert _run(DebugPrintRule(), file) == []

    def test_debugger_only_languages_have_no_print_patterns(self) -> None:
        assert _run(DebuggerRule(), added_file("Main.java", ["debugger;"])) == []


class TestStringLiterals:
    """A call quoted inside a string is text, not a leftover."""

    @pytest.mark.parametrize(
        ("path", "line"),
        [
            ("test_app.py", 'source = "breakpoint()"'),
            ("test_app.py", "source = 'import pdb; pdb.set_trace()'"),
            ("test_app.py", 'cases = ["x = 1", "breakpoint()"]'),
            ("test_app.py", 'message = "it\'s fine: breakpoint()"'),
            ("test_app.py", 'message = "say \\"hi\\" then breakpoint()"'),
            ("web/app.js", 'const hint = "remove the debugger;";'),
            ("web/app.js", "const hint = `add debugger; here`;"),
            ("main.go", "hint := `call runtime.Breakpoint() here`"),
        ],
    )
    def test_quoted_debugger_is_not_flagged(self, path: str, line: str) -> None:
        assert _run(DebuggerRule(), added_file(path, [line])) == []

    @pytest.mark.parametrize(
        ("path", "line"),
        [
            ("test_app.py", 'source = "print(value)"'),
            ("web/app.js", "const hint = 'console.log(value)';"),
            ("main.rs", 'let hint = "dbg!(value)";'),
            ("Main.java", 'String hint = "System.out.println(value)";'),
        ],
    )
    def test_quoted_print_is_not_flagged(self, path: str, line: str) -> None:
        assert _run(DebugPrintRule(), added_file(path, [line])) == []

    @pytest.mark.parametrize(
        ("path", "line", "call"),
        [
            ("app.py", 'name = "x"; breakpoint()', "breakpoint"),
            ("app.py", 'log("done"); breakpoint()  # "quoted"', "breakpoint"),
            ("app.py", "name = 'it\\'s'; breakpoint()", "breakpoint"),
            ("app.py", 'path = "C:\\\\"; breakpoint()', "breakpoint"),
        ],
    )
    def test_call_after_a_closed_string_is_flagged(self, path: str, line: str, call: str) -> None:
        (finding,) = _run(DebuggerRule(), added_file(path, [line]))
        assert finding.message == f"Debugger statement '{call}'"

    def test_real_call_after_a_quoted_one_is_flagged(self) -> None:
        file = added_file("app.py", ['hint = "breakpoint()"; breakpoint()'])
        assert len(_run(DebuggerRule(), file)) == 1

    def test_print_of_a_quoted_call_is_still_a_print(self) -> None:
        file = added_file("app.py", ['print("breakpoint()")'])
        assert _run(DebuggerRule(), file) == []
        (finding,) = _run(DebugPrintRule(), file)
        assert finding.message == "Debug output 'print'"

    def test_rust_lifetime_does_not_open_a_string(self) -> None:
        file = added_file("main.rs", ["fn show<'a>(value: &'a str) { dbg!(value); }"])
        (finding,) = _run(DebugPrintRule(), file)
        assert finding.message == "Debug output 'dbg!'"

    def test_string_opened_on_an_earlier_line_is_not_seen(self) -> None:
        file = added_file("test_app.py", ['source = """', "breakpoint()", '"""'])
        assert len(_run(DebuggerRule(), file)) == 1
