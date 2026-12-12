"""Builders for diffs and files used across the rule tests."""

from __future__ import annotations

from collections.abc import Sequence

from preflight.models import DiffFile
from preflight.parser import parse_diff


def added_file(path: str, lines: Sequence[str]) -> DiffFile:
    """A file that is new in the diff, with every line added."""
    body = "".join(f"+{line}\n" for line in lines)
    diff = (
        f"diff --git a/{path} b/{path}\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        f"+++ b/{path}\n"
        f"@@ -0,0 +1,{len(lines)} @@\n"
        f"{body}"
    )
    (file,) = parse_diff(diff)
    return file


def modified_file(
    path: str,
    *,
    context: Sequence[str] = (),
    removed: Sequence[str] = (),
    added: Sequence[str] = (),
) -> DiffFile:
    """An existing file: context lines first, then removals, then additions."""
    old_count = len(context) + len(removed)
    new_count = len(context) + len(added)
    body = (
        "".join(f" {line}\n" for line in context)
        + "".join(f"-{line}\n" for line in removed)
        + "".join(f"+{line}\n" for line in added)
    )
    diff = (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        f"@@ -1,{old_count} +1,{new_count} @@\n"
        f"{body}"
    )
    (file,) = parse_diff(diff)
    return file


def binary_file(path: str) -> DiffFile:
    """A binary file that is new in the diff."""
    diff = (
        f"diff --git a/{path} b/{path}\n"
        "new file mode 100644\n"
        f"Binary files /dev/null and b/{path} differ\n"
    )
    (file,) = parse_diff(diff)
    return file
