# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Rule IDs, exit codes, config keys and the JSON `schema_version` are the public interface. A change that breaks one of them is a major version.

## [Unreleased]

## [0.1.0] - 2026-12-16

First version.

### Added

- `preflight check`, the default command: checks staged changes, or `--unstaged`, `--all`, or `--branch BASE`.
- `--include-tests`, which lets PF002 and PF003 look at test files and fixtures too.
- A state-machine parser for unified diffs that handles renames, binary files, mode changes, quoted and non-ASCII paths, CRLF content and files without a trailing newline.
- Rules, all limited to the lines a change adds:
  - PF001 known credential formats, PF002 hardcoded credential assignments (also in shell commands, URL query strings and HTTP Basic and Bearer values), PF003 high-entropy strings.
  - PF004 debugger statements, PF005 debug output.
  - PF006 TODO-style comments.
  - PF007 large files, PF008 unexpected binary files.
  - PF009 merge conflict markers.
  - PF010 new source files without a matching test change.
  - PF011 personal data: email addresses, international phone numbers and IBANs.
- False-positive handling for lockfiles, integrity hashes, placeholders, template references and test fixtures.
- Redacted snippets: every finding masks each secret and piece of personal data on its line, whichever rule found it.
- Inline suppression with `# preflight: ignore[PF001]`.
- Configuration through `.preflight.toml` or `[tool.preflight]` in `pyproject.toml`: ignore globs, disabled rules, severity overrides and the file size limit. Invalid configuration is an error.
- Output as a terminal report grouped by file, JSON, or SARIF 2.1.0 for GitHub Code Scanning; `--output` writes a file.
- `--strict` to make warnings block and `--quiet` to show only blocking findings.
- Exit codes: `0` passed, `1` blocking findings, `2` could not run.
- `preflight pr-summary`: a Markdown pull request description with a summary, files by category, a risk checklist and a test plan.
- `preflight init`: writes a documented `.preflight.toml`; `--install-hook` installs a pre-commit hook and never replaces an existing one without `--force`.
- A hook definition for the pre-commit framework.
- A reproducible benchmark of secret detection (`python -m benchmark`): 107 labelled diffs, scored for git-preflight and, when installed, gitleaks and detect-secrets.
- The same comparison on Samsung's CredData, a third-party dataset that is downloaded separately (`python -m benchmark --creddata DIR`), one split at a time (`--split`), with and without `--include-tests`, and compared with the scores before tuning (`--before`).

[Unreleased]: https://github.com/uygarthecodemonster/git-preflight/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/uygarthecodemonster/git-preflight/releases/tag/v0.1.0
