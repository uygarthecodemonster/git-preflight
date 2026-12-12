"""SARIF 2.1.0 report, the format GitHub Code Scanning ingests."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from urllib.parse import quote

from preflight import __version__
from preflight.findings import Finding, Severity
from preflight.rules import Rule, all_rules
from preflight.runner import CheckResult

SARIF_VERSION = "2.1.0"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
TOOL_NAME = "git-preflight"
# SARIF has no "info" level; "note" is its lowest severity.
_LEVELS = {Severity.ERROR: "error", Severity.WARNING: "warning", Severity.INFO: "note"}


def build_sarif(result: CheckResult) -> dict[str, Any]:
    """Describe a result as a SARIF log with a single run.

    Every registered rule is listed in the tool metadata, including the ones
    without findings, so a dashboard can show what was checked.
    """
    rules = all_rules()
    index = {rule.id: position for position, rule in enumerate(rules)}
    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": TOOL_NAME,
                        "version": __version__,
                        "semanticVersion": __version__,
                        "rules": [_rule(rule) for rule in rules],
                    }
                },
                "columnKind": "unicodeCodePoints",
                "results": [_result(finding, index) for finding in result.findings],
            }
        ],
    }


def render_sarif(result: CheckResult) -> str:
    """Serialise a result as an indented SARIF document."""
    return json.dumps(build_sarif(result), indent=2)


def _rule(rule: Rule) -> dict[str, Any]:
    return {
        "id": rule.id,
        "name": "".join(word.capitalize() for word in rule.name.split("-")),
        "shortDescription": {"text": rule.description},
        "fullDescription": {"text": rule.description},
        "help": {"text": rule.fix},
        "defaultConfiguration": {"level": _LEVELS[rule.default_severity]},
    }


def _result(finding: Finding, index: dict[str, int]) -> dict[str, Any]:
    location: dict[str, Any] = {
        # A relative URI resolved against the repository root, which is how
        # GitHub maps a result to a file in the checkout.
        "artifactLocation": {"uri": quote(finding.path, safe="/"), "uriBaseId": "%SRCROOT%"}
    }
    if finding.line is not None:
        region: dict[str, Any] = {"startLine": finding.line}
        if finding.snippet:
            region["snippet"] = {"text": finding.snippet}
        location["region"] = region
    message = f"{finding.message}. {finding.fix}" if finding.fix else finding.message
    result: dict[str, Any] = {
        "ruleId": finding.rule_id,
        "level": _LEVELS[finding.severity],
        "message": {"text": message},
        "locations": [{"physicalLocation": location}],
        "partialFingerprints": {"preflightFinding/v1": _fingerprint(finding)},
    }
    if finding.rule_id in index:
        result["ruleIndex"] = index[finding.rule_id]
    return result


def _fingerprint(finding: Finding) -> str:
    """Identify a finding by what it is, not by where it is.

    The line number is left out on purpose: code scanning uses the
    fingerprint to recognise the same alert after unrelated lines move it.
    """
    identity = "\x00".join((finding.rule_id, finding.path, finding.snippet or finding.message))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
