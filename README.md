# git-preflight

git-preflight is a diff-aware pre-commit and pre-PR checker: it judges only the lines your change adds, which keeps false positives low (measured in two [reproducible benchmarks](#benchmark), one of which shows that it also finds far fewer secrets than gitleaks), and it helps you ship by drafting the pull request description and flagging new code that has no matching test change.

```console
$ git add -A
$ preflight
src/shop/checkout.py
      -   WARN   PF010  New source file has no matching test change (expected tests/test_checkout.py)
         fix: Add or update a test for the new file in the same change.
      5   ERROR  PF004  Debugger statement 'breakpoint'
         | breakpoint()
         fix: Remove the debugger statement before committing.
      7   WARN   PF005  Debug output 'print'
         | print(amount)
         fix: Remove the call, or use the project's logger if the output should stay.

src/shop/settings.py
      1   ERROR  PF001  AWS access key ID detected
         | AWS_ACCESS_KEY_ID = "AKIA****"
         fix: Remove the secret, rotate it, and load it from the environment or a secret manager.
      3   ERROR  PF002  Hardcoded credential assigned to 'db_password'
         | db_password = "9LJu****"
         fix: Load the value from the environment or a secret manager instead of hardcoding it.

preflight: 5 problems (3 errors, 2 warnings) in 2 of 4 changed files (staged changes).
$ echo $?
1
```

One of the other changed files in that run was a `package-lock.json` full of integrity hashes. It produced no findings. Secrets are never printed in full.

## Why another checker

- **Only added lines are judged.** A legacy file with ten old problems stays quiet when you change one unrelated line in it. You are told about what your change introduces, so a finding is always something you can fix now.
- **Few false positives by design.** Lockfiles, integrity hashes, placeholders such as `changeme` or `<your-key>`, test fixtures and UUIDs are recognised and skipped. Every rule has a stable ID and can be suppressed on one line, disabled, or downgraded.
- **It helps you ship.** `preflight pr-summary` writes the pull request body from the diff: what changed, grouped by area, a risk checklist that lists only the risks the change carries, and a test plan.
- **No network, no API keys, no model.** Everything is deterministic static analysis. The same diff gives the same result on every machine.
- **Works where you work.** Linux, macOS and Windows (CI runs on Linux and Windows); a terminal report, JSON, or SARIF for GitHub Code Scanning.

## Install

```console
pipx install git-preflight
```

or, inside a virtual environment, `pip install git-preflight`. Python 3.11 or newer is required. The command is called `preflight`.

To work on the tool itself:

```console
git clone https://github.com/uygarthecodemonster/git-preflight
cd git-preflight
pip install -e ".[dev]"
```

## Usage

### Check a change

```console
preflight                      # staged changes (same as: preflight check)
preflight --unstaged           # working tree changes that are not staged
preflight --all                # staged and unstaged together
preflight --branch main        # everything on this branch since it left main
```

| Option | Effect |
| --- | --- |
| `--strict` | Warnings block too. |
| `--quiet`, `-q` | Show only blocking findings; print nothing when the change passes. |
| `--include-tests` | Also look for secrets by name and randomness (PF002, PF003) in test files and fixtures, which those rules skip by default. |
| `--format`, `-f` | `terminal` (default), `json` or `sarif`. |
| `--output`, `-o FILE` | Write the report to a file (UTF-8, LF) instead of stdout. |
| `--config`, `-c FILE` | Use this config file instead of the discovered one. |

Exit codes are stable and meant for scripts:

| Code | Meaning |
| --- | --- |
| `0` | The change passed. Warnings may have been shown. |
| `1` | At least one blocking finding. |
| `2` | preflight could not run: bad usage, invalid config, or a git error. |

### Rules

| ID | Name | Default | What it reports |
| --- | --- | --- | --- |
| PF001 | secret-token | error | A credential in a known provider format: AWS, GitHub, Stripe, Slack, GitLab, npm, PyPI, Google, SendGrid, Twilio, OpenAI, Anthropic, Hugging Face, JWTs, private key headers, passwords in URLs. |
| PF002 | secret-assignment | error | A literal value assigned to a name such as `password`, `api_key` or `secret`. |
| PF003 | secret-entropy | warning | A random-looking string that may be a secret. |
| PF004 | debugger-statement | error | `breakpoint()`, `pdb.set_trace()`, `debugger;`, `binding.pry` and similar. |
| PF005 | debug-print | warning | `print`, `console.log`, `fmt.Println`, `dbg!` and similar, by file type. |
| PF006 | todo-comment | warning | A new `TODO`, `FIXME`, `HACK` or `XXX` comment. |
| PF007 | large-file | error | A file larger than the limit (500 KB by default). |
| PF008 | binary-artifact | warning | A new binary file that is not a recognised asset type. |
| PF009 | merge-conflict-marker | error | Leftover `<<<<<<<`, `=======`, `>>>>>>>` markers. |
| PF010 | missing-test | warning | A new source file without a matching test change. |

Errors block. Warnings are shown and block only with `--strict`.

To accept one line, end it with a suppression comment:

```python
def debug_here():
    breakpoint()  # preflight: ignore[PF004]
```

`# preflight: ignore` without an ID suppresses every rule on that line.

### Draft a pull request description

```console
preflight pr-summary                    # this branch against the detected base branch
preflight pr-summary --branch develop   # against a base you name
preflight pr-summary --staged           # the staged changes only
preflight pr-summary --out PR_BODY.md   # write a file instead of stdout
```

The output has four sections: Summary of Changes, Files Modified by Category, Risk/Impact Checklist and Test Plan. For the change above it contains, among other lines:

```markdown
## Risk/Impact Checklist

- [ ] Fix 3 blocking preflight findings: PF004 in `src/shop/checkout.py:5`, PF001 in `src/shop/settings.py:1`, PF002 in `src/shop/settings.py:3`.
- [ ] Dependency or build files changed (`package-lock.json`): confirm every version change is intended.

## Test Plan

- [ ] Run the tests added or changed here: `tests/test_settings.py`.
- [ ] Add tests for new files without a matching test: `src/shop/checkout.py`.
- [ ] Run the full test suite.
- [ ] Install dependencies from scratch in a clean environment.
```

With the GitHub CLI: `gh pr create --title "..." --body-file PR_BODY.md`.

### Set up a repository

```console
preflight init                  # write a documented .preflight.toml
preflight init --install-hook   # also install .git/hooks/pre-commit
```

Existing files are never overwritten unless you pass `--force`. The hook runs `preflight check` before every commit; `git commit --no-verify` skips it once.

## Configuration

Configuration is optional. preflight reads `.preflight.toml` in the repository root, or a `[tool.preflight]` table in `pyproject.toml`; the dedicated file wins if both exist.

```toml
# .preflight.toml
ignore = ["vendor/", "*.min.js", "docs/generated/**"]
disable = ["PF010"]
max_file_size_kb = 1000

[severity]
PF006 = "info"
PF005 = "error"
```

| Setting | Type | Default | Meaning |
| --- | --- | --- | --- |
| `ignore` | list of strings | `[]` | Gitignore-style globs, relative to the repository root. Matching files are not checked. |
| `disable` | list of rule IDs | `[]` | Rules to switch off. |
| `max_file_size_kb` | positive integer | `500` | Size limit for PF007. |
| `[severity]` | table of rule ID = level | empty | Report a rule as `error`, `warning` or `info`. `info` never blocks. |

An unknown setting, an unknown rule ID or a wrong type is an error with exit code 2, not a silently ignored typo.

## Benchmark

`benchmark/` contains 107 labelled diffs. 47 add a credential: provider tokens, private keys, passwords in URLs and generated values under names like `password`. 60 only look as if they do: placeholders, lockfile hashes, base64 blobs, public keys, UUIDs and other identifiers, test fixtures. Each scanner checks the same staged changes with its default rules.

| Tool | Precision | Recall | F1 | False positive rate | TP | FP | FN | TN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| git-preflight (blocking findings) | 100.0% | 87.2% | 93.2% | 0.0% | 41 | 0 | 6 | 60 |
| git-preflight (all findings) | 93.3% | 89.4% | 91.3% | 5.0% | 42 | 3 | 5 | 57 |
| gitleaks 8.30.1 | 97.2% | 74.5% | 84.3% | 1.7% | 35 | 1 | 12 | 59 |
| detect-secrets 1.5.0 | 71.2% | 78.7% | 74.7% | 25.0% | 37 | 15 | 10 | 45 |

"Blocking findings" are the errors that stop a commit. "All findings" adds the entropy warnings.

What the numbers say, including the parts that are not flattering:

- preflight blocked 41 of the 47 secrets and none of the 60 benign cases.
- It **missed six secrets**: a password in a PHP `define()` call, a password inside a .NET connection string, a bearer token in a `curl` header, `curl -u user:password`, a `Basic` authorization header, and a random key under a name that says nothing. The last one is reported as a warning; the other five are not reported at all.
- Its warnings add three false alarms: a public JWKS, a Stripe publishable key and a reCAPTCHA site key.
- gitleaks found 35 secrets and flagged one benign case (the reCAPTCHA site key). It **does better than preflight in two ways**: it finds the bearer token in the `curl` header, which preflight does not report at all, and its single false alarm is fewer than the three that preflight's warnings produce. What it misses that preflight blocks are the three passwords in connection URLs and several generated passwords under names like `password` or `SECRET_KEY`.
- detect-secrets found 37 secrets and flagged 15 benign cases. It does better on one case: it reports the unnamed random key that preflight only warns about.

Read the results with their limits in mind. The dataset was written by the author of the rules, it is small and synthetic, the provider-token cases use the formats the rules were written for, and every tool runs with defaults (detect-secrets is normally used with an audited baseline, which removes repeat false positives). No rule was changed after the first run. Two fake key formats in the dataset were corrected after gitleaks was added, because they were unfair to it. [DESIGN.md](DESIGN.md#the-benchmark) describes how the dataset was built and in what order, and [benchmark/RESULTS.md](benchmark/RESULTS.md) lists every miss and every false alarm for each tool.

Reproduce it:

```console
pip install -e ".[dev,bench]"
python -m benchmark
```

### On a dataset this project did not write

The table above comes from cases written by the author of the rules. To check it against someone else's labels, the same tools were run on [CredData](https://github.com/Samsung/CredData) (J. Yun et al., *Project CredData: A Dataset of Credentials for Research*, Samsung, 2021): 11,024 files from 337 public repositories, in which its maintainers labelled 15,270 lines as credentials. Every file was staged as a newly added file and each tool checked the staged change with its default rules.

Counted by labelled line, the way CredData's own benchmark counts:

| Tool | Precision | Recall | F1 | Credentials found | Reports |
| --- | --- | --- | --- | --- | --- |
| git-preflight (blocking findings) | 80.6% | 16.5% | 27.4% | 2,520 | 3,079 |
| git-preflight (all findings) | 77.9% | 16.7% | 27.5% | 2,547 | 3,219 |
| gitleaks 8.30.1 | 83.6% | 45.9% | 59.2% | 7,004 | 8,326 |
| detect-secrets 1.5.0 | 28.6% | 23.1% | 25.6% | 3,526 | 14,213 |

These results are much less favourable than the synthetic ones:

- **preflight misses most of what is labelled.** It finds one labelled credential in six. gitleaks finds almost one in two.
- **gitleaks is also slightly more precise** (83.6% against 80.6%). On this dataset the "few false positives" claim holds against detect-secrets, not against gitleaks.
- **A third of the labels come from one repository**, nearly all from its test directories, and gitleaks finds most of them. Without that repository, recall is 21.7% for gitleaks, 17.0% for preflight and 34.5% for detect-secrets.
- **Two thirds of the labels are in test directories.** CredData counts a credential in a test as real. preflight's generic rules skip test paths on purpose, and it finds 13.1% there. Outside test directories it finds 23.9%, gitleaks 21.8% and detect-secrets 32.1%.
- **preflight is strong on fixed formats and weak on generic ones.** It finds 100% of the private keys, 98% of the JSON Web Tokens and 86% of the credentials in URLs (gitleaks: 0% of those). It finds 5% to 11% of what CredData labels as a generic key, password or secret.

How this compares with published figures:

- CredData's maintainers report 52.6% precision and 24.4% recall for gitleaks, and 14.2% and 38.1% for detect-secrets (their README, table dated April 2022). That is not the same measurement as the one above. The dataset had 4,583 labelled credentials then and has more than three times as many now, the tool versions are years apart, and they scanned a directory where this benchmark stages files.
- On SecretBench, a different dataset, Basak et al. report 46% precision and 88% recall for gitleaks (*A Comparative Study of Software Secrets Reporting by Secret Detection Tools*, ESEM 2023). SecretBench was not measured here: its data is only released after signing a data protection agreement with its authors.

No rule was changed because of these results, and the lines preflight missed were not inspected. [benchmark/RESULTS-CREDDATA.md](benchmark/RESULTS-CREDDATA.md) has the full tables, including scores by file, by category and for a held-out fifth of the repositories. [DESIGN.md](DESIGN.md#the-external-benchmark-creddata) describes the conversion and its limits.

Reproduce it with a copy of CredData generated by its `download_data.py`, kept outside this repository:

```console
python -m benchmark --creddata /path/to/CredData
```

## Continuous integration

### GitHub Actions with Code Scanning

```yaml
name: preflight
on: pull_request

permissions:
  contents: read
  security-events: write

jobs:
  preflight:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0 # the base branch is needed for --branch
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install git-preflight
      - run: >
          preflight check --branch "origin/${{ github.base_ref }}"
          --format sarif --output preflight.sarif
      - uses: github/codeql-action/upload-sarif@v3
        if: always()
        with:
          sarif_file: preflight.sarif
```

The job fails when a blocking finding is reported, and the findings appear as annotations on the pull request.

### pre-commit framework

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/uygarthecodemonster/git-preflight
    rev: v0.1.0
    hooks:
      - id: preflight
```

## How it works

[DESIGN.md](DESIGN.md) explains the diff parser, the secret detection and the trade-offs behind each decision. [CONTRIBUTING.md](CONTRIBUTING.md) covers the development setup and how tests handle fake secrets.

## Known limits

- Only text that the diff adds is checked. A secret that is already in the repository is not found; use a history scanner for that.
- `--all` and `--unstaged` do not include untracked files. Stage a new file to have it checked.
- A string or comment that starts on an earlier line is invisible from a single added line, so a debugger call inside a multi-line string is still reported.
- Secret detection is pattern and entropy based. A password made of ordinary words, without a telling variable name, is not detected.

## License

MIT. See [LICENSE](LICENSE).
