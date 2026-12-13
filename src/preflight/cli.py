"""Command-line interface.

Exit codes are part of the contract with CI systems and git hooks:

* ``0``: the change passed.
* ``1``: blocking findings were reported.
* ``2``: preflight could not do its job (bad usage, bad config, git failure).
"""

from __future__ import annotations

import io
import os
import sys
import traceback
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from rich.console import Console
from typer.core import TyperGroup

from preflight import __version__
from preflight.config import CONFIG_FILE_NAME, ConfigError
from preflight.git import (
    DiffMode,
    DiffSource,
    GitError,
    commit_subjects,
    default_base,
    repo_root,
)
from preflight.parser import DiffParseError
from preflight.report.json_report import render_json
from preflight.report.sarif import render_sarif
from preflight.report.terminal import render_terminal
from preflight.runner import CheckResult, run_check
from preflight.scaffold import ScaffoldError, install_hook, write_config
from preflight.summary import build_pr_summary

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2
DEBUG_VARIABLE = "PREFLIGHT_DEBUG"
DEFAULT_COMMAND = "check"


class OutputFormat(StrEnum):
    """How the report is written."""

    TERMINAL = "terminal"
    JSON = "json"
    SARIF = "sarif"


_ROOT_OPTIONS = frozenset({"--help", "--version"})


class DefaultCommandGroup(TyperGroup):
    """A command group that runs ``check`` when no command is named.

    ``preflight``, ``preflight --all`` and ``preflight -q`` all mean the
    corresponding ``preflight check`` invocation, which is what a git hook
    or a developer in a hurry types.
    """

    # The context type is annotated loosely because typer bundles its own
    # copy of click in recent releases and imports the real one in older ones.
    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        names_command = bool(args) and (args[0] in self.commands or args[0] in _ROOT_OPTIONS)
        if not names_command:
            args = [DEFAULT_COMMAND, *args]
        return super().parse_args(ctx, args)


app = typer.Typer(
    name="preflight",
    cls=DefaultCommandGroup,
    help="Diff-aware checks for local Git changes, before you commit or open a pull request.",
    epilog="Running preflight without a command is the same as running preflight check.",
    add_completion=False,
    pretty_exceptions_enable=False,
)


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"git-preflight {__version__}")
        raise typer.Exit(EXIT_OK)


@app.callback()
def root(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_print_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """Diff-aware checks for local Git changes."""


def fail(message: object) -> NoReturn:
    """Report a problem that stopped preflight from running, and exit with 2."""
    typer.echo(f"preflight: error: {message}", err=True)
    raise typer.Exit(EXIT_ERROR)


def _select_source(unstaged: bool, all_changes: bool, branch: str | None) -> DiffSource:
    chosen = [
        name
        for name, given in (("--unstaged", unstaged), ("--all", all_changes), ("--branch", branch))
        if given
    ]
    if len(chosen) > 1:
        fail(f"{' and '.join(chosen)} cannot be combined; choose one comparison")
    if unstaged:
        return DiffSource(DiffMode.UNSTAGED)
    if all_changes:
        return DiffSource(DiffMode.ALL)
    if branch:
        return DiffSource(DiffMode.BRANCH, branch)
    return DiffSource(DiffMode.STAGED)


@app.command()
def check(
    unstaged: Annotated[
        bool, typer.Option("--unstaged", help="Check unstaged changes instead of staged ones.")
    ] = False,
    all_changes: Annotated[
        bool, typer.Option("--all", help="Check staged and unstaged changes together.")
    ] = False,
    branch: Annotated[
        str | None,
        typer.Option(
            "--branch",
            metavar="BASE",
            help="Check the commits on this branch since it diverged from BASE.",
        ),
    ] = None,
    quiet: Annotated[
        bool,
        typer.Option("--quiet", "-q", help="Show only blocking findings; print nothing if clean."),
    ] = False,
    strict: Annotated[bool, typer.Option("--strict", help="Treat warnings as blocking.")] = False,
    include_tests: Annotated[
        bool,
        typer.Option(
            "--include-tests",
            help="Also look for secrets by name and randomness (PF002, PF003) in test files "
            "and fixtures, which those rules skip by default.",
        ),
    ] = False,
    output_format: Annotated[
        OutputFormat, typer.Option("--format", "-f", help="Report format.")
    ] = OutputFormat.TERMINAL,
    config: Annotated[
        Path | None,
        typer.Option("--config", "-c", metavar="FILE", help="Use this config file."),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", metavar="FILE", help="Write the report to FILE instead of stdout."
        ),
    ] = None,
) -> None:
    """Check changes for secrets, debug leftovers and other problems.

    Staged changes are checked by default. Exits with 1 when a blocking
    finding is reported and with 2 when the check could not run.
    """
    source = _select_source(unstaged, all_changes, branch)
    try:
        result = run_check(Path.cwd(), source, config_path=config, include_tests=include_tests)
    except (GitError, ConfigError, DiffParseError) as error:
        fail(error)
    blocking = result.is_blocking(strict=strict)
    shown = result.only_errors() if quiet else result
    if output is not None:
        write_text(output, _render(shown, output_format, strict=strict))
    elif output_format is not OutputFormat.TERMINAL:
        typer.echo(_render(shown, output_format, strict=strict), nl=False)
    elif shown.findings or not quiet:
        render_terminal(shown, Console())
    raise typer.Exit(EXIT_FINDINGS if blocking else EXIT_OK)


def _render(result: CheckResult, output_format: OutputFormat, *, strict: bool) -> str:
    """Render a result as text that ends with a newline."""
    if output_format is OutputFormat.JSON:
        return render_json(result, strict=strict) + "\n"
    if output_format is OutputFormat.SARIF:
        return render_sarif(result) + "\n"
    stream = io.StringIO()
    render_terminal(result, Console(file=stream, color_system=None))
    return stream.getvalue()


@app.command("pr-summary")
def pr_summary(
    branch: Annotated[
        str | None,
        typer.Option(
            "--branch",
            metavar="BASE",
            help="Describe the commits since this branch diverged from BASE. "
            "Detected from the remote's default branch when omitted.",
        ),
    ] = None,
    staged: Annotated[
        bool, typer.Option("--staged", help="Describe the staged changes instead of a branch.")
    ] = False,
    out: Annotated[
        Path | None,
        typer.Option("--out", "-o", metavar="FILE", help="Write the Markdown to FILE."),
    ] = None,
    config: Annotated[
        Path | None,
        typer.Option("--config", "-c", metavar="FILE", help="Use this config file."),
    ] = None,
) -> None:
    """Draft a pull request description in Markdown.

    The text is derived from the diff and the check results alone, so it is
    the same every time for the same change. Always exits with 0 when a
    summary was produced: this command drafts, it does not gate.
    """
    if staged and branch:
        fail("--staged and --branch cannot be combined; choose one comparison")
    try:
        root = repo_root(Path.cwd())
        source = DiffSource(DiffMode.STAGED) if staged else _branch_source(root, branch)
        result = run_check(root, source, config_path=config)
        commits = commit_subjects(root, source.base) if source.base else []
    except (GitError, ConfigError, DiffParseError) as error:
        fail(error)
    text = build_pr_summary(result, commits)
    if out is None:
        typer.echo(text, nl=False)
    else:
        write_text(out, text)
        typer.echo(f"preflight: wrote {out}", err=True)


def _branch_source(root: Path, branch: str | None) -> DiffSource:
    base = branch or default_base(root)
    if base is None:
        fail("cannot detect a base branch; pass --branch BASE, or --staged for staged changes")
    return DiffSource(DiffMode.BRANCH, base)


@app.command()
def init(
    with_hook: Annotated[
        bool,
        typer.Option(
            "--install-hook", help="Also install a pre-commit hook that runs 'preflight check'."
        ),
    ] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Overwrite files that already exist.")
    ] = False,
) -> None:
    """Write a documented .preflight.toml into the repository root.

    Existing files are never replaced without --force. With --install-hook
    an existing config is kept as it is, so the hook can be added later.
    """
    try:
        root = repo_root(Path.cwd())
        # The hook goes first: if it is refused, nothing has been written yet.
        hook = install_hook(root, force=force) if with_hook else None
        config = root / CONFIG_FILE_NAME
        keep_config = with_hook and config.exists() and not force
        if not keep_config:
            write_config(root, force=force)
    except (GitError, ScaffoldError) as error:
        fail(error)
    typer.echo(f"{'Kept existing' if keep_config else 'Wrote'} {config}")
    if hook is not None:
        path, written = hook
        state = "Installed" if written else "Already installed:"
        typer.echo(f"{state} pre-commit hook {path}")


def write_text(path: Path, text: str) -> None:
    """Write a report file as UTF-8 with LF line endings on every platform.

    Shell redirection is not a substitute: PowerShell re-encodes redirected
    output, which corrupts JSON and SARIF for the tools that read them.
    """
    try:
        path.write_text(text, encoding="utf-8", newline="\n")
    except OSError as error:
        fail(f"cannot write {path}: {error.strerror}")


def main() -> None:
    """Entry point of the ``preflight`` command."""
    for stream in (sys.stdout, sys.stderr):
        # A finding may quote any character. On a console that cannot encode
        # it, show a replacement instead of crashing mid-report.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        app()
    except Exception as error:
        # An unhandled exception would exit with 1, which callers read as
        # "blocking findings". A crash is not a verdict about the change.
        if os.environ.get(DEBUG_VARIABLE):
            traceback.print_exc()
        typer.echo(f"preflight: internal error: {error!r}", err=True)
        typer.echo(f"Set {DEBUG_VARIABLE}=1 for a traceback and please report this.", err=True)
        sys.exit(EXIT_ERROR)
