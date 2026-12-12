"""Tests for the rule registry and the metadata every rule must carry."""

from __future__ import annotations

import re

import pytest

from preflight.findings import Severity
from preflight.rules import RULE_CLASSES, Rule, all_rules, rule_ids


def test_ids_are_unique() -> None:
    ids = [rule_class.id for rule_class in RULE_CLASSES]
    assert len(ids) == len(set(ids))


def test_rule_ids_lists_every_registered_rule() -> None:
    assert rule_ids() == {rule_class.id for rule_class in RULE_CLASSES}


def test_all_rules_are_instances_ordered_by_id() -> None:
    rules = all_rules()
    assert [rule.id for rule in rules] == sorted(rule_ids())
    assert all(isinstance(rule, Rule) for rule in rules)


@pytest.mark.parametrize("rule", all_rules(), ids=lambda rule: rule.id)
def test_rule_metadata_is_complete(rule: Rule) -> None:
    assert re.fullmatch(r"PF\d{3}", rule.id)
    assert re.fullmatch(r"[a-z]+(-[a-z]+)*", rule.name)
    assert rule.description.endswith(".")
    assert rule.fix.endswith(".")
    assert isinstance(rule.default_severity, Severity)
