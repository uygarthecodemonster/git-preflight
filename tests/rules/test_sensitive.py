"""Tests that every snippet masks every secret and piece of personal data on its line.

Values are put together at test time, so that this file holds no complete
one and its own check stays quiet.
"""

from __future__ import annotations

from itertools import pairwise

import pytest

from preflight.models import DiffFile
from preflight.rules import RuleContext, all_rules
from preflight.rules.sensitive import redact_line, sensitive_spans
from tests import tokens
from tests.helpers import added_file

EMAIL = "jan.jansen" + "@" + "acme-industries.nl"
PASSWORD = "Xk9pLm2Q" + "r7vT"
RANDOM = "q7Zr2LmX9vKp4TnW8sYb3HcJ6fDg1RaE"


def _snippets(file: DiffFile) -> dict[str, str]:
    context = RuleContext(files=(file,))
    return {
        finding.rule_id: finding.snippet
        for rule in all_rules()
        for finding in rule.check_file(file, context)
        if finding.snippet is not None
    }


def test_an_address_is_masked_in_a_secret_finding_and_a_password_in_pf011() -> None:
    line = f'creds = {{"email": "{EMAIL}", "password": "{PASSWORD}"}}'
    snippets = _snippets(added_file("app.py", [line]))
    assert set(snippets) == {"PF002", "PF011"}
    for snippet in snippets.values():
        assert EMAIL not in snippet
        assert PASSWORD not in snippet
        assert snippet == 'creds = {"email": "jan.****", "password": "Xk9p****"}'


def test_a_token_and_a_random_value_are_masked_in_every_finding() -> None:
    token = tokens.stripe_key()
    line = f'pay("{token}", "{RANDOM}", "{EMAIL}")'
    snippets = _snippets(added_file("billing.js", [line]))
    assert {"PF001", "PF003", "PF011"} <= set(snippets)
    for snippet in snippets.values():
        assert token not in snippet
        assert RANDOM not in snippet
        assert EMAIL not in snippet


def test_overlapping_spans_are_merged() -> None:
    line = f"https://deploy:{PASSWORD}@git.acme-industries.nl and {EMAIL}"
    spans = sensitive_spans("notes.md", line)
    assert spans == sorted(spans)
    assert all(end < start for (_, end), (start, _) in pairwise(spans))


@pytest.mark.parametrize("line", ["", "nothing to see here", "x = compute(1, 2)"])
def test_a_line_without_anything_sensitive_is_unchanged(line: str) -> None:
    assert redact_line("app.py", line) == line
