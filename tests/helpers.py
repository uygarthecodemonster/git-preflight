"""Builders for diffs and files used across the tests, and a helper for CLI text."""

from __future__ import annotations

import re
from collections.abc import Sequence

from preflight.models import DiffFile
from preflight.parser import parse_diff

# Colour and style sequences ("ESC [ ... m" and friends), and the "ESC ] ... "
# sequences terminals use for hyperlinks and titles.
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def plain_text(text: str) -> str:
    """Remove terminal styling from text that Typer rendered.

    Typer draws help and usage errors with rich and forces colour when it
    sees ``GITHUB_ACTIONS``, ``FORCE_COLOR`` or ``PY_COLORS``, even though the
    output is captured. The same help text then reads "Usage:" on a laptop
    and "ESC[1;33mUsage: ESC[0m" in CI. Tests that read such text compare
    the words, so they strip the styling first.

    Reports that preflight prints itself are compared as they are, because
    their styling is part of what those tests check. ``GITHUB_ACTIONS`` does
    not change them, and the ``plain_output`` fixture in ``tests/conftest.py``
    clears ``FORCE_COLOR``, which would.
    """
    return _ANSI.sub("", text)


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
