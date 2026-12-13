"""Base classes every rule builds on."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import ClassVar

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.paths import is_test_path

DEFAULT_MAX_FILE_SIZE = 500 * 1024
_MAX_SNIPPET_LENGTH = 200


@dataclass(frozen=True)
class RuleContext:
    """Everything a rule may need besides the file it is looking at.

    ``files`` is the whole change, for rules that relate files to each other.
    ``file_sizes`` maps a path to the size in bytes of its new version, when
    the caller could ask git for it. ``include_tests`` asks the rules that
    skip test files by default to check them too.
    """

    files: tuple[DiffFile, ...] = ()
    max_file_size: int = DEFAULT_MAX_FILE_SIZE
    file_sizes: Mapping[str, int] = field(default_factory=dict)
    include_tests: bool = False


class Rule(ABC):
    """A check with a stable identity.

    The ID never changes once released, because users refer to it in config
    files and suppression comments.
    """

    id: ClassVar[str]
    name: ClassVar[str]
    description: ClassVar[str]
    default_severity: ClassVar[Severity]
    fix: ClassVar[str]

    @abstractmethod
    def check_file(self, file: DiffFile, context: RuleContext) -> Iterator[Finding]:
        """Yield the findings for one changed file."""

    def finding(
        self,
        file: DiffFile,
        message: str,
        *,
        line: DiffLine | None = None,
        snippet: str | None = None,
    ) -> Finding:
        """Build a finding with this rule's identity and defaults.

        The snippet defaults to the content of ``line``. Rules that match
        sensitive text pass a redacted snippet instead.
        """
        if snippet is None and line is not None:
            snippet = line.content
        return Finding(
            rule_id=self.id,
            severity=self.default_severity,
            path=file.path,
            line=line.new_lineno if line is not None else None,
            message=message,
            snippet=_clip(snippet.strip()) if snippet is not None else None,
            fix=self.fix,
        )


class LineRule(Rule):
    """A rule that judges added lines one at a time.

    Only added lines are visited, so nobody is blamed for code they did not
    touch.

    Rules that judge a value by its name or its randomness set
    ``skips_test_files``: tests and fixtures are full of dummy values that
    look real. The skip is lifted when the context says ``include_tests``.
    """

    skips_test_files: ClassVar[bool] = False

    def applies_to(self, file: DiffFile) -> bool:
        """Return False to skip a file entirely, for example by extension."""
        return True

    def check_file(self, file: DiffFile, context: RuleContext) -> Iterator[Finding]:
        if file.is_binary or not self.applies_to(file):
            return
        if self.skips_test_files and not context.include_tests and is_test_path(file.path):
            return
        for line in file.added_lines:
            yield from self.check_line(file, line)

    @abstractmethod
    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        """Yield the findings for one added line."""


def _clip(text: str) -> str:
    if len(text) <= _MAX_SNIPPET_LENGTH:
        return text
    return text[: _MAX_SNIPPET_LENGTH - 1] + "…"
