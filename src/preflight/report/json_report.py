"""Machine-readable JSON report."""

from __future__ import annotations

import json
from typing import Any

from preflight import __version__
from preflight.findings import Severity
from preflight.rules import all_rules
from preflight.runner import CheckResult

SCHEMA_VERSION = 1


def build_json(result: CheckResult, *, strict: bool = False) -> dict[str, Any]:
    """Describe a result as plain data.

    ``schema_version`` changes only when a field is removed or changes
    meaning, so scripts can rely on the shape between releases.
    """
    names = {rule.id: rule.name for rule in all_rules()}
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "git-preflight", "version": __version__},
        "source": {"mode": result.source.mode.value, "base": result.source.base},
        "summary": {
            "files_checked": len(result.files),
            "findings": len(result.findings),
            "errors": result.count(Severity.ERROR),
            "warnings": result.count(Severity.WARNING),
            "infos": result.count(Severity.INFO),
            "blocking": result.is_blocking(strict=strict),
        },
        "findings": [
            {
                "rule_id": finding.rule_id,
                "rule_name": names.get(finding.rule_id),
                "severity": finding.severity.value,
                "path": finding.path,
                "line": finding.line,
                "message": finding.message,
                "snippet": finding.snippet,
                "fix": finding.fix,
            }
            for finding in result.findings
        ],
    }


def render_json(result: CheckResult, *, strict: bool = False) -> str:
    """Serialise a result as indented JSON.

    Non-ASCII characters are escaped, so the output is safe on any console
    encoding and in any pipe.
    """
    return json.dumps(build_json(result, strict=strict), indent=2)
