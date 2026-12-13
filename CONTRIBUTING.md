# Contributing

Thanks for helping. This page covers the setup, the checks every change must pass, how fake secrets are handled, and how to add a rule.

## Setup

Python 3.11 or newer and git are required.

```console
git clone https://github.com/uygarthecodemonster/git-preflight
cd git-preflight
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Checks

Every commit has to pass all four. CI runs the same commands on Linux and Windows with Python 3.11 and 3.12.

```console
ruff check .
ruff format --check .
mypy
pytest --cov
```

`mypy` runs in strict mode over `src` and `tests`. The test run fails below 90% coverage; the floor is set in `pyproject.toml`.

Then run the tool on your own change:

```console
git add -A
preflight check
```

## Fake secrets and push protection

A secret scanner needs secrets to test against, and that is a problem: GitHub push protection rejects any push that contains a string shaped like a real token, in any file and in any commit. A blocked push cannot be fixed by a later commit, because the offending commit is still in the history. Other scanners would also flag this project for its own fixtures.

So the rule is simple: **no file in this repository contains a literal, token-shaped string.** That includes tests, fixtures, benchmark data, documentation and commit messages. There are three ways to get the strings a test needs.

1. **Build them at test time.** `tests/tokens.py` has a builder for every provider format that preflight knows. Each one joins a prefix to a deterministic pseudo-random body, so the value is stable between runs but never appears in a file:

   ```python
   from tests import tokens


   def test_github_token_is_reported() -> None:
       line = f'TOKEN = "{tokens.github_token()}"'
       ...
   ```

   For a one-off, concatenate the parts yourself, for example `"ghp_" + "a" * 36`. Never write the joined string out.

2. **Use documented example values.** Some providers publish credentials that are meant for documentation, such as the example access key ID in the AWS documentation. These are safe to commit. Prefer the builders anyway, because preflight's own placeholder filter may skip a value that contains `EXAMPLE`.

3. **Encode what must be stored.** A data file that has to hold complete strings stores them encoded, for example reversed or as base64, and the loader decodes them.

Expected output in tests is safe to write literally, because preflight redacts every secret it reports: a snippet shows the first four characters and `****`.

A value that is not a secret but that gitleaks reports anyway, such as a hash used as a negative case, gets `# gitleaks:allow` at the end of its line. If such a value is already in a commit, add that finding's fingerprint to `.gitleaksignore`, with a comment saying what it is, so that a scan of the full history stays clean.

**Before every commit that touches fixtures, tests or benchmark data, run `preflight check` on the staged diff.** If it reports PF001 for a test file, a literal slipped in. Do not suppress it; build the value instead.

If a token-shaped literal has already been committed locally, it has to be removed from the history before pushing. Rewriting is the only fix in that case, so check before you commit.

## Commits

History is part of the project. Please keep to these rules:

- One logical change per commit, with its tests in the same commit.
- Every commit passes the checks above. No work-in-progress commits.
- [Conventional Commits](https://www.conventionalcommits.org): `type(scope): imperative summary`, at most 72 characters. Types: `feat`, `fix`, `test`, `refactor`, `docs`, `build`, `ci`, `chore`. Scopes in use: `parser`, `rules`, `secrets`, `config`, `cli`, `sarif`, `bench`.
- The body explains why the change is needed. The diff already shows what changed.
- A bug found later is fixed in a new `fix:` commit. Published history is not rewritten.

## Adding a rule

1. Pick the next free ID (`PF011`, ...). IDs are permanent: they appear in user configs and suppression comments, so an ID is never reused or renumbered.
2. Subclass `LineRule` in `src/preflight/rules/` if the rule looks at one added line at a time, or `Rule` if it needs the whole file or the whole change. Set `id`, `name`, `description`, `default_severity` and `fix`.
3. Register the class in `RULE_CLASSES` in `src/preflight/rules/__init__.py`. The registry is an explicit tuple on purpose: nothing is discovered by import side effects.
4. Add tests next to the others in `tests/rules/`. Cover lines that must be reported and, just as carefully, lines that look similar and must not be.
5. Document the rule in the table in `README.md`. The starter config written by `preflight init` lists rules from the registry, so it updates itself.

A rule should only ever report something the author of the change can act on. If a pattern cannot tell a real problem from a harmless look-alike, make it a warning, or leave it out.

## Changing secret detection or the benchmark

A change to a secret pattern, a threshold or the placeholder filter moves the benchmark numbers, and so does a new case in `benchmark/cases.toml`. Regenerate the results and commit them in the same change:

```console
pip install -e ".[dev,bench]"
python -m benchmark --write
```

A test fails when `benchmark/RESULTS.md` no longer matches a fresh run of preflight.

Two rules keep the benchmark worth reading:

- **Say so when you tune.** If a rule changes because of what the benchmark showed, record the change and the numbers before and after in the benchmark section of `DESIGN.md`. A reader has to be able to tell a measurement from a fit.
- **Label first, run second.** Decide whether a new case is a secret before running any tool on it, and never change a label because a tool disagreed with it. New cases use the `%%name%%` templates from `benchmark/generate.py`, so the file never holds a token-shaped string.

### The external dataset

`benchmark/RESULTS-CREDDATA.md` holds results on Samsung's CredData, which is built from credentials leaked in real projects. `DESIGN.md` explains how to generate a copy and run the benchmark on it. Three rules apply:

- **Never commit any of it.** Not a file, not a line, not a path, not the saved findings. Keep the dataset outside this repository. Only scripts and the generated results document, which holds counts, belong here.
- **Tune on the tuning split only.** A detection change that is motivated by CredData is developed by looking at repositories in the tuning split (`benchmark.creddata.split_of`). The held-out split is run once, afterwards, to report the effect.
- **Write it down.** Record the change in the CredData section of `DESIGN.md` with the scores of both splits before and after, and regenerate the results document in the same change.

## Releasing

Publishing a release on GitHub runs `.github/workflows/release.yml`. It runs the checks above on Linux and Windows with Python 3.11 and 3.12, as CI does; macOS is not tested. Then it confirms that the tag is `v` plus the version in `src/preflight/__init__.py`, that `CHANGELOG.md` has a dated heading for that version, and that the release is marked as a pre-release on GitHub exactly when the version is one (`0.2.0rc1`). PyPI never accepts the same version twice, so a final version must not go out from a release marked as a pre-release. It builds the sdist and the wheel, installs each into a fresh environment, and runs it: `preflight --version`, then a staged password that must be blocked. Only then does it upload both packages to PyPI. The upload uses Trusted Publishing, so no API token is stored anywhere. PyPI trusts this repository's `release.yml` in the `pypi` environment.

To release a version:

1. Set `__version__` in `src/preflight/__init__.py`, and give the version a dated heading in `CHANGELOG.md`, in one commit on `main`.
2. Create a GitHub release with a new tag `v<version>` on that commit, and publish it.

The two scripts the workflow uses, in `.github/scripts/`, run locally too: `check-release.sh v0.1.0 false` from the repository root, and `smoke-test.sh dist/<package> 0.1.0` after `python -m build`.
