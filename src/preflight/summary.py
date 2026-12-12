"""Builds a Markdown pull request description from a checked change.

Everything here is derived from the diff and the findings. No network, no
model, no guessing: the same change always produces the same text.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, FileStatus
from preflight.paths import Category, categorize, is_migration
from preflight.runner import CheckResult

_MAX_LISTED = 5
_LARGE_CHANGE_LINES = 500
_MISSING_TEST_RULE = "PF010"


def build_pr_summary(result: CheckResult, commits: Sequence[str] = ()) -> str:
    """Return a pull request body with four sections, ending in a newline."""
    files = result.files
    sections = [
        _summary_section(result, commits),
        _files_section(files),
        _risk_section(result),
        _test_plan_section(result),
    ]
    return "\n\n".join(sections) + "\n"


def _code(path: str) -> str:
    return f"`{path}`"


def _listed(paths: Iterable[str]) -> str:
    """Join paths for a sentence, naming at most a handful."""
    items = list(paths)
    shown = ", ".join(_code(path) for path in items[:_MAX_LISTED])
    extra = len(items) - _MAX_LISTED
    return f"{shown} and {extra} more" if extra > 0 else shown


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _line_counts(files: Iterable[DiffFile]) -> tuple[int, int]:
    added = removed = 0
    for file in files:
        added += file.added_count
        removed += file.removed_count
    return added, removed


def _paths(files: Iterable[DiffFile], category: Category) -> list[str]:
    return [file.path for file in files if categorize(file.path) is category]


def _summary_section(result: CheckResult, commits: Sequence[str]) -> str:
    files = result.files
    lines = ["## Summary of Changes", ""]
    if not files:
        lines.append(f"No changes found in the {result.source.description}.")
        return "\n".join(lines)
    statuses = Counter(file.status for file in files)
    breakdown = ", ".join(
        f"{statuses[status]} {status.value}" for status in FileStatus if statuses[status]
    )
    added, removed = _line_counts(files)
    lines.append(
        f"- {_plural(len(files), 'file')} changed ({breakdown}), +{added} -{removed} lines."
    )
    categories = Counter(categorize(file.path) for file in files)
    areas = ", ".join(
        f"{category.value} ({categories[category]})"
        for category in Category
        if categories[category]
    )
    lines.append(f"- Areas touched: {areas}.")
    lines.append(f"- Compared: {result.source.description}.")
    if commits:
        lines += ["", f"Commits ({len(commits)}):", ""]
        lines += [f"- {subject}" for subject in commits]
    return "\n".join(lines)


def _describe(file: DiffFile) -> str:
    name = _code(file.path)
    if file.status is FileStatus.RENAMED and file.old_path:
        name = f"{_code(file.old_path)} -> {_code(file.path)}"
    if file.is_binary:
        detail = "binary"
    elif file.hunks:
        detail = f"+{file.added_count} -{file.removed_count}"
    elif _mode_changed(file):
        detail = f"mode {file.old_mode} -> {file.new_mode}"
    else:
        detail = "no content change"
    return f"- {name} ({file.status.value}, {detail})"


def _files_section(files: Sequence[DiffFile]) -> str:
    lines = ["## Files Modified by Category"]
    if not files:
        return "\n".join([*lines, "", "None."])
    for category in Category:
        members = [file for file in files if categorize(file.path) is category]
        if members:
            lines += ["", f"### {category.value} ({len(members)})", ""]
            lines += [_describe(file) for file in members]
    return "\n".join(lines)


def _mode_changed(file: DiffFile) -> bool:
    return bool(file.old_mode and file.new_mode and file.old_mode != file.new_mode)


def _risk_section(result: CheckResult) -> str:
    files = result.files
    removed_paths = [
        file.old_path
        for file in files
        if file.status in (FileStatus.DELETED, FileStatus.RENAMED) and file.old_path
    ]
    new_binaries = [
        file.path for file in files if file.is_binary and file.status is FileStatus.ADDED
    ]
    # Each entry: the paths that raise the risk, what happened, what to confirm.
    candidates = [
        (
            _paths(files, Category.DEPENDENCIES),
            "Dependency or build files changed",
            "confirm every version change is intended",
        ),
        (
            _paths(files, Category.CI),
            "CI/CD configuration changed",
            "confirm the pipeline still runs and still gates merges",
        ),
        (
            _paths(files, Category.CONFIG),
            "Configuration changed",
            "confirm every environment has matching values",
        ),
        (
            [file.path for file in files if is_migration(file.path)],
            "Database migrations included",
            "confirm they are reversible and safe on production data",
        ),
        (
            removed_paths,
            "Files deleted or renamed",
            "confirm nothing still refers to the old paths",
        ),
        (
            new_binaries,
            "Binary files added",
            "confirm they belong in the repository",
        ),
        (
            [file.path for file in files if _mode_changed(file)],
            "File permissions changed",
            "confirm the new mode is intended",
        ),
    ]
    risks = [
        f"{what} ({_listed(paths)}): {confirm}." for paths, what, confirm in candidates if paths
    ]
    added, removed = _line_counts(files)
    if added + removed > _LARGE_CHANGE_LINES:
        risks.append(f"Large change (+{added} -{removed} lines): consider splitting it for review.")
    lines = ["## Risk/Impact Checklist", "", _findings_item(result)]
    if risks:
        lines += [f"- [ ] {risk}" for risk in risks]
    else:
        lines.append(
            "- [x] No dependency, CI, configuration, migration, deletion or permission changes."
        )
    return "\n".join(lines)


def _location(finding: Finding) -> str:
    return f"{finding.path}:{finding.line}" if finding.line else finding.path


def _findings_item(result: CheckResult) -> str:
    errors = [finding for finding in result.findings if finding.severity is Severity.ERROR]
    if errors:
        where = ", ".join(
            f"{finding.rule_id} in {_code(_location(finding))}" for finding in errors[:_MAX_LISTED]
        )
        more = f" and {len(errors) - _MAX_LISTED} more" if len(errors) > _MAX_LISTED else ""
        return f"- [ ] Fix {_plural(len(errors), 'blocking preflight finding')}: {where}{more}."
    if result.findings:
        counts = Counter(finding.rule_id for finding in result.findings)
        detail = ", ".join(f"{rule_id} x{count}" for rule_id, count in sorted(counts.items()))
        return f"- [ ] Review {_plural(len(result.findings), 'preflight warning')} ({detail})."
    return "- [x] preflight check reports no findings."


def _test_plan_section(result: CheckResult) -> str:
    files = result.files
    lines = ["## Test Plan", ""]
    live = [file for file in files if file.status is not FileStatus.DELETED]
    tests = _paths(live, Category.TESTS)
    sources = _paths(live, Category.SOURCE)
    untested = [
        finding.path for finding in result.findings if finding.rule_id == _MISSING_TEST_RULE
    ]
    if tests:
        lines.append(f"- [ ] Run the tests added or changed here: {_listed(tests)}.")
    if untested:
        lines.append(f"- [ ] Add tests for new files without a matching test: {_listed(untested)}.")
    if sources and not tests:
        lines.append(
            "- [ ] No test files changed: add tests, or note which existing tests cover this."
        )
    if sources or tests or _paths(live, Category.DEPENDENCIES):
        lines.append("- [ ] Run the full test suite.")
    if _paths(live, Category.DEPENDENCIES):
        lines.append("- [ ] Install dependencies from scratch in a clean environment.")
    if _paths(live, Category.DOCS):
        lines.append("- [ ] Check that the changed documentation renders correctly.")
    if len(lines) == 2:
        lines.append("- [ ] Describe how this change was verified.")
    return "\n".join(lines)
