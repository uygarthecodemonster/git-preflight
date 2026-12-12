"""Thin wrapper around the ``git`` command line."""

from __future__ import annotations

import subprocess
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

# Options that make the diff independent of the user's git configuration:
# no colour codes, no external diff or textconv filters, default prefixes
# even with diff.noprefix or diff.mnemonicPrefix set, and rename detection
# even with diff.renames disabled.
_DIFF_OPTIONS = (
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--src-prefix=a/",
    "--dst-prefix=b/",
    "--find-renames",
)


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


def hooks_dir(root: Path) -> Path:
    """Return the directory git runs hooks from in the repository at ``root``.

    Asking git instead of assuming ``.git/hooks`` keeps this correct for
    linked worktrees and for repositories that set ``core.hooksPath``.
    """
    output = run_git(["rev-parse", "--git-path", "hooks"], root)
    return root / output.strip()


class DiffMode(StrEnum):
    """Which two states of the repository are compared."""

    STAGED = "staged"
    UNSTAGED = "unstaged"
    ALL = "all"
    BRANCH = "branch"


@dataclass(frozen=True)
class DiffSource:
    """A comparison to run: a mode, plus the base ref for branch mode."""

    mode: DiffMode = DiffMode.STAGED
    base: str | None = None

    @property
    def description(self) -> str:
        """A phrase for reports: what was checked."""
        if self.mode is DiffMode.BRANCH:
            return f"changes since {self.base}"
        return {
            DiffMode.STAGED: "staged changes",
            DiffMode.UNSTAGED: "unstaged changes",
            DiffMode.ALL: "staged and unstaged changes",
        }[self.mode]


def read_diff(root: Path, source: DiffSource) -> str:
    """Return the unified diff for ``source`` in the repository at ``root``."""
    if source.mode is DiffMode.STAGED:
        revisions = ["--cached"]
    elif source.mode is DiffMode.UNSTAGED:
        revisions = []
    elif source.mode is DiffMode.ALL:
        revisions = [_head_or_empty_tree(root)]
    else:
        if not source.base:
            raise GitError("branch mode needs a base ref")
        revisions = [f"{source.base}...HEAD"]
    try:
        return run_git(["diff", *_DIFF_OPTIONS, *revisions, "--"], root)
    except GitError as error:
        if source.mode is DiffMode.BRANCH:
            raise GitError(f"cannot compare against {source.base!r}: {error}") from error
        raise


def has_commits(root: Path) -> bool:
    """False in a freshly initialised repository, where HEAD points nowhere."""
    try:
        run_git(["rev-parse", "--verify", "--quiet", "HEAD"], root)
    except GitError:
        return False
    return True


def _head_or_empty_tree(root: Path) -> str:
    """``HEAD``, or the empty tree when there is no commit to compare with."""
    if has_commits(root):
        return "HEAD"
    # Hashing an empty tree gives its ID in the repository's own hash
    # algorithm, so this also works in SHA-256 repositories.
    return run_git(["hash-object", "-t", "tree", "--stdin"], root, stdin="").strip()


def file_sizes(root: Path, paths: Iterable[str], source: DiffSource) -> dict[str, int]:
    """Return the size in bytes of the new version of each path.

    The new version lives in a different place per mode: the working tree
    for unstaged and all, the index for staged, and ``HEAD`` for branch.
    Paths that cannot be resolved are left out.
    """
    wanted = list(paths)
    if not wanted:
        return {}
    if source.mode in (DiffMode.UNSTAGED, DiffMode.ALL):
        return _working_tree_sizes(root, wanted)
    prefix = ":" if source.mode is DiffMode.STAGED else "HEAD:"
    return _object_sizes(root, wanted, prefix)


def _working_tree_sizes(root: Path, paths: Sequence[str]) -> dict[str, int]:
    sizes = {}
    for path in paths:
        file = root / path
        if file.is_file():
            sizes[path] = file.stat().st_size
    return sizes


def _object_sizes(root: Path, paths: Sequence[str], prefix: str) -> dict[str, int]:
    """Ask git for blob sizes in one ``cat-file`` call instead of one per file."""
    # A path containing a newline cannot be sent through the line protocol.
    names = [path for path in paths if "\n" not in path]
    request = "".join(f"{prefix}{path}\n" for path in names)
    output = run_git(["cat-file", "--batch-check=%(objecttype) %(objectsize)"], root, stdin=request)
    sizes = {}
    for path, line in zip(names, output.splitlines(), strict=False):
        kind, _, size = line.partition(" ")
        if kind == "blob" and size.isdigit():
            sizes[path] = int(size)
    return sizes


_BASE_CANDIDATES = ("origin/main", "origin/master", "main", "master")


def default_base(root: Path) -> str | None:
    """Guess the branch a pull request would target.

    The remote's default branch wins when it is known. Otherwise the usual
    names are tried, remote-tracking branches first because a local ``main``
    may lag behind the remote one.
    """
    try:
        head = run_git(["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"], root)
    except GitError:
        head = ""
    for candidate in (head.strip(), *_BASE_CANDIDATES):
        if candidate and _ref_exists(root, candidate):
            return candidate
    return None


def _ref_exists(root: Path, ref: str) -> bool:
    try:
        run_git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], root)
    except GitError:
        return False
    return True


def commit_subjects(root: Path, base: str) -> list[str]:
    """Subjects of the commits on HEAD that are not on ``base``, oldest first."""
    try:
        output = run_git(["log", "--reverse", "--no-merges", "--format=%s", f"{base}..HEAD"], root)
    except GitError as error:
        raise GitError(f"cannot list commits since {base!r}: {error}") from error
    return [line for line in output.splitlines() if line]
