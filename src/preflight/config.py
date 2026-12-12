"""User configuration for a preflight run."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from preflight.findings import Severity

DEFAULT_MAX_FILE_SIZE_KB = 500


@dataclass(frozen=True)
class Config:
    """Settings for one run. The defaults apply when no config file exists."""

    ignore: tuple[str, ...] = ()
    disable: frozenset[str] = frozenset()
    severity: Mapping[str, Severity] = field(default_factory=dict)
    max_file_size_kb: int = DEFAULT_MAX_FILE_SIZE_KB
    source: Path | None = None

    @property
    def max_file_size(self) -> int:
        """The size limit in bytes."""
        return self.max_file_size_kb * 1024

    def is_enabled(self, rule_id: str) -> bool:
        return rule_id not in self.disable

    def severity_for(self, rule_id: str, default: Severity) -> Severity:
        """The severity to report a rule at, honouring any override."""
        return self.severity.get(rule_id, default)
