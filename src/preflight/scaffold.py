"""Files that ``preflight init`` writes into a repository."""

from __future__ import annotations

from pathlib import Path

from preflight.config import CONFIG_FILE_NAME, DEFAULT_MAX_FILE_SIZE_KB
from preflight.rules import all_rules

_CONFIG_HEAD = f"""\
# Configuration for git-preflight.
#
# Every setting is optional and the values below are the defaults, so this
# file changes nothing until you edit it. The same settings can live in
# pyproject.toml under [tool.preflight]; this file wins if both exist.

# Files to skip, as gitignore-style globs relative to the repository root.
# Example: ignore = ["vendor/**", "*.min.js", "docs/generated/"]
ignore = []

# Rule IDs to switch off completely.
# Example: disable = ["PF006", "PF010"]
disable = []

# Largest file, in kilobytes, that may be added before PF007 reports it.
max_file_size_kb = {DEFAULT_MAX_FILE_SIZE_KB}

# Report a rule at another level. "error" blocks the commit. "warning" is
# shown and blocks only with --strict. "info" is shown and never blocks.
[severity]
# PF006 = "info"
# PF005 = "error"

# To accept a single line, end it with a comment such as:
#   # preflight: ignore[PF001]
#
# Rules and their default levels:
"""


class ScaffoldError(Exception):
    """A file could not be created."""


def default_config_text() -> str:
    """The documented starter config. It parses to exactly the defaults."""
    rows = [
        f"#   {rule.id}  {rule.default_severity.value:<7}  {rule.name:<22}  {rule.description}"
        for rule in all_rules()
    ]
    return _CONFIG_HEAD + "\n".join(rows) + "\n"


def write_config(root: Path, *, force: bool = False) -> Path:
    """Write the starter config into ``root`` and return its path.

    An existing file holds someone's decisions, so it is only replaced when
    ``force`` is set.
    """
    path = root / CONFIG_FILE_NAME
    if path.exists() and not force:
        raise ScaffoldError(f"{path} already exists; use --force to overwrite it")
    try:
        path.write_text(default_config_text(), encoding="utf-8", newline="\n")
    except OSError as error:
        raise ScaffoldError(f"cannot write {path}: {error.strerror}") from error
    return path
