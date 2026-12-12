"""Files that ``preflight init`` writes into a repository."""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

from preflight.config import CONFIG_FILE_NAME, DEFAULT_MAX_FILE_SIZE_KB
from preflight.git import hooks_dir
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


HOOK_NAME = "pre-commit"

_HOOK_TEMPLATE = """\
#!/bin/sh
# Installed by git-preflight (preflight init --install-hook).
# Checks the staged changes before each commit; a non-zero exit stops it.
# To skip the check once: git commit --no-verify
if command -v preflight >/dev/null 2>&1; then
    exec preflight check
fi
if [ -x {python} ]; then
    exec {python} -m preflight check
fi
echo "preflight: command not found; install git-preflight or remove this hook" >&2
echo "preflight: to commit anyway, run: git commit --no-verify" >&2
exit 1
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


def hook_script(python: str | None = None) -> str:
    """The pre-commit hook: a POSIX shell wrapper around ``preflight check``.

    Git runs hooks through ``sh`` on every platform, Windows included. The
    hook prefers ``preflight`` from ``PATH`` and falls back to the interpreter
    that installed it, because a commit made from an editor or a GUI often
    runs without the virtual environment on ``PATH``.
    """
    interpreter = Path(python or sys.executable).as_posix()
    return _HOOK_TEMPLATE.format(python=shlex.quote(interpreter))


def install_hook(
    root: Path, *, force: bool = False, python: str | None = None
) -> tuple[Path, bool]:
    """Install the pre-commit hook for the repository at ``root``.

    Returns the hook's path and whether it was written. An identical hook is
    left alone. Any other existing hook is somebody's work and is only
    replaced when ``force`` is set.
    """
    path = hooks_dir(root) / HOOK_NAME
    script = hook_script(python)
    try:
        if path.exists():
            if path.read_bytes() == script.encode("utf-8"):
                return path, False
            if not force:
                raise ScaffoldError(f"{path} already exists; use --force to overwrite it")
        path.parent.mkdir(parents=True, exist_ok=True)
        # A carriage return after "#!/bin/sh" makes the hook unrunnable.
        path.write_text(script, encoding="utf-8", newline="\n")
        path.chmod(0o755)
    except OSError as error:
        raise ScaffoldError(f"cannot write {path}: {error.strerror}") from error
    return path, True
