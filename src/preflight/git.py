"""Thin wrapper around the ``git`` command line."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path


class GitError(Exception):
    """git is missing, the directory is not a repository, or a command failed."""


def run_git(args: Sequence[str], cwd: Path, *, stdin: str | None = None) -> str:
    """Run ``git`` and return its standard output.

    Output is read as bytes and decoded as UTF-8 here. Text mode would decode
    with the locale encoding and translate line endings, both of which differ
    between platforms and would change what the diff parser sees.
    """
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            check=False,
            input=stdin.encode("utf-8") if stdin is not None else None,
        )
    except FileNotFoundError as error:
        raise GitError("git executable not found; is git installed and on PATH?") from error
    except OSError as error:
        raise GitError(f"cannot run git in {cwd}: {error.strerror}") from error
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise GitError(detail or f"git {args[0]} exited with status {result.returncode}")
    return result.stdout.decode("utf-8", errors="replace")


def repo_root(cwd: Path) -> Path:
    """Return the top-level directory of the repository containing ``cwd``."""
    try:
        output = run_git(["rev-parse", "--show-toplevel"], cwd)
    except GitError as error:
        if "not a git repository" in str(error):
            raise GitError(f"not inside a git repository: {cwd}") from error
        raise
    return Path(output.strip())
