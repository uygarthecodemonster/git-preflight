"""Static checks that run against a parsed diff.

Rules are registered in one explicit tuple. Nothing is discovered by
importing modules for their side effects, so the set of rules and their order
are the same on every run.
"""

from __future__ import annotations

from preflight.rules.base import LineRule, Rule, RuleContext
from preflight.rules.companion import MissingTestRule
from preflight.rules.conflicts import MergeConflictRule
from preflight.rules.debug import DebuggerRule, DebugPrintRule
from preflight.rules.files import BinaryArtifactRule, LargeFileRule
from preflight.rules.personal import PersonalDataRule
from preflight.rules.secrets import GenericSecretRule, HighEntropyRule, KnownTokenRule
from preflight.rules.todos import TodoRule

RULE_CLASSES: tuple[type[Rule], ...] = (
    BinaryArtifactRule,
    DebuggerRule,
    GenericSecretRule,
    HighEntropyRule,
    KnownTokenRule,
    DebugPrintRule,
    LargeFileRule,
    MergeConflictRule,
    MissingTestRule,
    PersonalDataRule,
    TodoRule,
)

__all__ = ["RULE_CLASSES", "LineRule", "Rule", "RuleContext", "all_rules", "rule_ids"]


def all_rules() -> tuple[Rule, ...]:
    """Instantiate every registered rule, ordered by ID."""
    return tuple(rule_class() for rule_class in sorted(RULE_CLASSES, key=lambda cls: cls.id))


def rule_ids() -> frozenset[str]:
    """The IDs users may refer to in configuration and suppression comments."""
    return frozenset(rule_class.id for rule_class in RULE_CLASSES)
