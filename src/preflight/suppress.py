"""Inline suppression comments: ``# preflight: ignore[PF001]``."""

from __future__ import annotations

import re

# The comment syntax of the host language is deliberately not matched, so the
# directive works after ``#``, ``//``, ``--`` or inside ``/* */`` alike.
_DIRECTIVE = re.compile(r"preflight:\s*ignore(?:\[(?P<ids>[^\]]*)\])?")


def is_suppressed(content: str, rule_id: str) -> bool:
    """True if the line carries a directive that covers ``rule_id``.

    ``preflight: ignore[PF001, PF005]`` silences the listed rules and a bare
    ``preflight: ignore`` silences every rule on that line.
    """
    match = _DIRECTIVE.search(content)
    if match is None:
        return False
    ids = match.group("ids")
    if ids is None:
        return True
    return rule_id in {item.strip().upper() for item in ids.split(",")}
