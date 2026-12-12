"""Command-line interface.

Exit codes are part of the contract with CI systems and git hooks:

* ``0``: the change passed.
* ``1``: blocking findings were reported.
* ``2``: preflight could not do its job (bad usage, bad config, git failure).
"""

from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from rich.console import Console

from preflight import __version__
from preflight.config import ConfigError
from preflight.git import DiffMode, DiffSource, GitError
from preflight.parser import DiffParseError
from preflight.report.terminal import render_terminal
from preflight.runner import run_check

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2
DEBUG_VARIABLE = "PREFLIGHT_DEBUG"

app = typer.Typer(
    name="preflight",
    help="Diff-aware checks for local Git changes, before you commit or open a pull request.",
    add_completion=False,
    no_args_is_help=True,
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
    config: Annotated[
        Path | None,
        typer.Option("--config", "-c", metavar="FILE", help="Use this config file."),
    ] = None,
) -> None:
    """Check changes for secrets, debug leftovers and other problems.

    Staged changes are checked by default. Exits with 1 when a blocking
    finding is reported and with 2 when the check could not run.
    """
    source = _select_source(unstaged, all_changes, branch)
    try:
        result = run_check(Path.cwd(), source, config_path=config)
    except (GitError, ConfigError, DiffParseError) as error:
        fail(error)
    blocking = result.is_blocking(strict=strict)
    shown = result.only_errors() if quiet else result
    if shown.findings or not quiet:
        render_terminal(shown, Console())
    raise typer.Exit(EXIT_FINDINGS if blocking else EXIT_OK)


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
