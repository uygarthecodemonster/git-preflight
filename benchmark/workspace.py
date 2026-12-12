"""Turns the cases into one staged change in a throwaway repository.

Every tool is run the way it runs before a commit: on what is staged. Each
case lives in its own directory, so a finding maps back to its case by the
first path component, and the rest of the path stays what the case says. The
file name matters: scanners treat ``package-lock.json`` or ``tests/`` paths
differently from ordinary source files.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterable, Sequence
from pathlib import Path

from benchmark.dataset import Case

_BASE_MESSAGE = "base"


class WorkspaceError(RuntimeError):
    """The benchmark repository could not be set up."""


def case_directory(index: int) -> str:
    """The directory of the case at ``index`` in dataset order."""
    return f"c{index + 1:03d}"


def git_environment() -> dict[str, str]:
    """An environment in which git ignores the machine's configuration.

    Line-ending conversion, hooks or signing settings of the person running
    the benchmark must not change what the tools see.
    """
    environment = dict(os.environ)
    for variable in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        environment.pop(variable, None)
    environment.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="benchmark",
        GIT_AUTHOR_EMAIL="benchmark@example.com",
        GIT_COMMITTER_NAME="benchmark",
        GIT_COMMITTER_EMAIL="benchmark@example.com",
    )
    return environment


def _git(root: Path, *args: str) -> None:
    result = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args],
        cwd=root,
        env=git_environment(),
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise WorkspaceError(f"git {' '.join(args)} failed: {detail}")


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def materialise(cases: Sequence[Case], root: Path) -> dict[str, str]:
    """Create a repository in ``root`` with every case staged.

    The "before" side of modified files is committed first, so those cases
    show up as modifications with context lines. Returns a map from case
    directory to case ID.
    """
    try:
        return _materialise(cases, root)
    except OSError as error:
        raise WorkspaceError(f"cannot set up {root}: {error.strerror}") from error


def _materialise(cases: Sequence[Case], root: Path) -> dict[str, str]:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q", "-b", "main")
    directories: dict[str, str] = {}
    for index, case in enumerate(cases):
        directory = case_directory(index)
        directories[directory] = case.id
        if case.before is not None:
            _write(root, f"{directory}/{case.path}", case.before)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "--allow-empty", "-m", _BASE_MESSAGE)
    for index, case in enumerate(cases):
        _write(root, f"{case_directory(index)}/{case.path}", case.content)
    _git(root, "add", "-A")
    return directories


def stage_copies(root: Path, files: Iterable[tuple[str, Path]]) -> None:
    """Create a repository in ``root`` with a copy of each file staged as new.

    ``files`` pairs the path a file gets in the repository with where to copy
    it from. Bytes are copied untouched, so line numbers stay those of the
    source. Nothing is committed: to every tool this is one change that adds
    all the files.
    """
    try:
        root.mkdir(parents=True, exist_ok=True)
        _git(root, "init", "-q", "-b", "main")
        for relative, source in files:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    except OSError as error:
        raise WorkspaceError(f"cannot set up {root}: {error.strerror}") from error
    _git(root, "add", "-A")


def cases_for_paths(paths: Sequence[str], directories: dict[str, str]) -> set[str]:
    """Map reported file paths back to the IDs of the cases they belong to."""
    found: set[str] = set()
    for path in paths:
        directory = path.replace("\\", "/").removeprefix("./").split("/", 1)[0]
        if directory in directories:
            found.add(directories[directory])
    return found
