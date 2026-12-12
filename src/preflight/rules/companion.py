"""PF010: new source files that arrive without a test change."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import PurePosixPath

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, FileStatus
from preflight.paths import is_source_file, is_test_path
from preflight.rules.base import Rule, RuleContext

# Files that hold wiring or configuration rather than behaviour worth a test.
_EXEMPT_NAMES = frozenset({"__init__.py", "__main__.py", "setup.py", "manage.py"})
_EXEMPT_SUFFIXES = (".d.ts", ".config.js", ".config.ts", ".config.mjs", ".config.cjs")
_EXEMPT_DIRECTORIES = frozenset({"docs", "examples", "scripts", "migrations", "benchmark"})


class MissingTestRule(Rule):
    """Warns when a new source file has no test added or changed with it."""

    id = "PF010"
    name = "missing-test"
    description = "A new source file is added without a matching test change."
    default_severity = Severity.WARNING
    fix = "Add or update a test for the new file in the same change."

    def check_file(self, file: DiffFile, context: RuleContext) -> Iterator[Finding]:
        if not _needs_test(file):
            return
        stem = _normalise(PurePosixPath(file.path).stem)
        for other in context.files:
            if other.status is FileStatus.DELETED or not is_test_path(other.path):
                continue
            if stem in _normalise(PurePosixPath(other.path).name):
                return
        yield self.finding(
            file, f"New source file has no matching test change (expected {_suggest(file.path)})"
        )


def _needs_test(file: DiffFile) -> bool:
    if file.status is not FileStatus.ADDED or file.is_binary or file.added_count == 0:
        return False
    path = PurePosixPath(file.path)
    if not is_source_file(file.path) or is_test_path(file.path):
        return False
    if path.name in _EXEMPT_NAMES or path.name.endswith(_EXEMPT_SUFFIXES):
        return False
    return not any(part.lower() in _EXEMPT_DIRECTORIES for part in path.parts[:-1])


def _normalise(name: str) -> str:
    """Reduce a file name to lower-case letters and digits for comparison.

    ``UserLogin``, ``user_login`` and ``user-login`` all become ``userlogin``,
    so a test is recognised whatever naming convention the project uses.
    """
    return "".join(char for char in name.lower() if char.isalnum())


def _suggest(path: str) -> str:
    """Name the test file a reader would expect for ``path``."""
    parsed = PurePosixPath(path)
    stem, extension = parsed.stem, parsed.suffix.lower()
    if extension == ".py":
        return f"tests/test_{stem}.py"
    if extension in (".go", ".rs", ".dart"):
        return str(parsed.with_name(f"{stem}_test{extension}"))
    if extension in (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"):
        return str(parsed.with_name(f"{stem}.test{extension}"))
    if extension == ".rb":
        return f"spec/{stem}_spec.rb"
    if extension in (".java", ".kt", ".cs", ".scala", ".swift", ".php"):
        return f"{stem}Test{extension}"
    return f"a test for {parsed.name}"
