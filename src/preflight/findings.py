"""What a rule reports: a finding with a severity."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Severity(StrEnum):
    """How serious a finding is. Only ``ERROR`` blocks by default."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

    @property
    def rank(self) -> int:
        """Sort key: the most severe level has the lowest rank."""
        return _RANKS[self]


_RANKS = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}


@dataclass(frozen=True, slots=True)
class Finding:
    """One problem reported by one rule.

    ``line`` is the line number in the new version of the file, or ``None``
    for findings about the file as a whole. ``snippet`` is the offending line
    as it may be shown to the user, so rules redact secrets before storing it.
    """

    rule_id: str
    severity: Severity
    path: str
    line: int | None
    message: str
    snippet: str | None = None
    fix: str = ""

    @property
    def is_blocking(self) -> bool:
        return self.severity is Severity.ERROR

    @property
    def sort_key(self) -> tuple[str, int, str]:
        """Order by file, then line (file-level findings first), then rule."""
        return (self.path, self.line or 0, self.rule_id)
