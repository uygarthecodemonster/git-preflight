# Design

This document explains how git-preflight works and why it is built this way. It is written for someone who has to explain the code to another engineer, so each section states the decision, the alternative that was rejected, and the cost of the choice.

## The pipeline

```text
git diff  ->  parse_diff  ->  DiffFile / DiffHunk / DiffLine  ->  run_rules  ->  Finding  ->  report
(git.py)      (parser.py)     (models.py)                         (engine.py)                 (report/)
```

Each stage is a pure function of the previous stage's output, except the first, which runs git. Nothing after `git.py` touches the repository, the network or the clock. That is why the parser, the rules and the reports can each be tested with plain strings, and why the same diff always produces the same report.

`runner.run_check` wires the stages together and returns a `CheckResult`. The CLI only chooses a comparison, calls the runner, picks a renderer and maps the result to an exit code.

## Why only added lines

A check that runs before every commit has to be right almost every time, or people switch it off. Whole-file scanners fail that test in old codebases: touch one line in a legacy file and the tool reports ten problems that were there for years. None of them was caused by the change, the author usually cannot fix them now, and so the reports are ignored. Once reports are ignored, the one that matters is ignored too.

Judging only added lines gives every finding two properties: the author of the change introduced it, and they can fix it before committing. Context lines and removed lines are parsed, because line numbers depend on them, but no line rule ever sees them (`LineRule.check_file` iterates `file.added_lines` only). Deleting a file full of secrets passes, because nothing was added.

The costs are real and deliberate:

- A secret that is already in the repository is not found. That is the job of a history scanner, run once, not of a pre-commit check.
- A single added line has no memory. The line cannot know that it sits inside a multi-line string or a block comment that opened earlier. Rules therefore decide from the line alone and err towards reporting.

Rules that are about a file rather than a line (size, binary content, missing tests) still only look at files the change adds or modifies.

## The diff parser

### Why a state machine

`git diff` output looks line-oriented, and the tempting implementation is a loop that decides what each line is by its first characters: `+++` starts a new path, `@@` starts a hunk, `+` is an addition. That is wrong, because the same prefixes occur inside file content:

- Removing the line `-- comment` from a SQL file produces the diff line `--- comment`, which looks exactly like an old-file header.
- Adding the line `++ b/x` produces `+++ b/x`, which looks like a new-file header.
- A file that documents diffs can contain `@@ -1 +1 @@` or `diff --git a/x b/x` as ordinary content.

A prefix-sniffing parser splits such a file in two or loses lines, and the reported line numbers drift. For a tool whose whole output is "file, line, problem", that is the worst possible bug.

The meaning of a line depends on where it is, so the parser tracks where it is. It has four states:

| State | Meaning | Leaves when |
| --- | --- | --- |
| `PREAMBLE` | Before the first `diff --git` line. | A file header starts. |
| `FILE_HEADER` | Inside one file's header lines (`index`, `---`, `+++`, `rename from`, mode lines). | An `@@` line starts a hunk, a binary marker appears, or the next file starts. |
| `HUNK` | Inside a hunk body. | The hunk's announced lines have all been consumed. |
| `BINARY_PATCH` | Inside the base85 payload of a `GIT binary patch`. | The next file starts. |

The important transition is the exit from `HUNK`. A hunk header `@@ -10,3 +10,4 @@` announces exactly how many old and new lines follow. The parser counts them down: a context line consumes one of each, a removal one old line, an addition one new line. While the counts are above zero, every line is hunk content no matter what it looks like. Only when both reach zero can the next line be a header. This is what makes `--- comment` unambiguous, and it is the reason the parser is a state machine and not a set of regular expressions.

The alternative of asking git for a machine format (`--numstat`, `--raw`) was rejected because those formats do not carry the added text, which is what the rules need.

### What it handles

- **Line numbers.** Each `DiffLine` carries `old_lineno` and `new_lineno`, computed from the hunk header and advanced per line type. An added line has no old number and a removed line no new number.
- **`\ No newline at end of file`.** The marker is not a content line and consumes no count. It sets `no_newline_at_eof` on the line before it.
- **Paths.** Git quotes a path that contains spaces at the end, quotes, control characters or (by default) non-ASCII bytes, using C-style escapes with octal bytes. The parser unquotes them and decodes the bytes as UTF-8, so `"caf\303\251.py"` becomes `café.py`. The `diff --git a/x b/y` line is ambiguous for unquoted paths with spaces, so paths are taken from the `---`/`+++` and `rename` lines when those exist and the header line is only a fallback (used for mode-only changes, empty files and binary files).
- **Renames and copies.** `rename from`/`rename to` set the status to `renamed` and keep both paths. A copy is reported as an added file.
- **Mode changes.** `old mode`/`new mode` and the mode on `new file mode`/`deleted file mode` are recorded. A mode-only change is a file with no hunks.
- **Binary files.** Both `Binary files a/x and b/x differ` and `GIT binary patch` set `is_binary` and produce no hunks.
- **CRLF.** The text is split on `\n` only. `str.splitlines` would also split on form feeds and Unicode line separators that are legitimate file content. One trailing `\r` is then removed from each line, which covers both CRLF file content and CRLF-translated output.
- **Empty input.** An empty diff is an empty list, not an error.

Malformed input (a hunk header that does not parse, a hunk that ends early) raises `DiffParseError`, which the CLI reports with exit code 2. A wrong answer would be worse than no answer.

### What it does not handle

Combined diffs (`diff --cc`, produced for unmerged paths during a conflict) have a different line format with one prefix column per parent. They are skipped. Conflict markers are still caught once the file is staged, because staging turns it into an ordinary diff.

### How git is called

All git access is in `git.py`. Every diff is requested with:

```text
--no-color --no-ext-diff --no-textconv --src-prefix=a/ --dst-prefix=b/ --find-renames
```

A user's git configuration can change the output format (`diff.noprefix`, `diff.mnemonicPrefix`, external diff drivers, `color.ui=always`). Pinning these flags means the parser sees one dialect regardless of the machine.

Output is read as bytes and decoded as UTF-8 with replacement, never through the locale. On Windows the locale encoding is a legacy code page, and decoding through it corrupts paths and content.

The comparison modes map to git like this:

| Mode | Command | Notes |
| --- | --- | --- |
| staged (default) | `git diff --cached` | Against the empty tree before the first commit. |
| `--unstaged` | `git diff` | Index against working tree. |
| `--all` | `git diff HEAD` | Untracked files are not included. |
| `--branch BASE` | `git diff BASE...HEAD` | Three dots: from the merge base, so commits that landed on the base meanwhile are not attributed to the branch. |

## Rules

A rule is a class with a stable ID, a name, a default severity and a one-line fix suggestion. `Rule.check_file(file, context)` yields findings for one `DiffFile`. `LineRule` is the common case: it implements `check_line` and is fed added lines of non-binary files. `RuleContext` gives file-level rules what a single file cannot know: every file in the change, the size limit and the file sizes.

Decisions worth knowing:

- **The registry is an explicit tuple** (`RULE_CLASSES`). There is no plugin discovery and no import side effect, so the set of rules is readable in one place and startup stays fast.
- **IDs are permanent.** `PF001` appears in configs, suppression comments, SARIF and CI logs. An ID is never reused.
- **The engine owns policy; rules own detection.** Ignore globs, disabled rules, severity overrides and inline suppression are applied in `engine.run_rules`. A rule cannot forget to honour them.
- **Ignored files stay in the context.** A file matched by an ignore glob is not checked, but file-relating rules still see it. Otherwise ignoring `tests/` would make the missing-test rule fire for every source file.
- **Output order is fixed.** Findings are sorted by path, line and rule ID, so a report does not depend on registration order.

### Severity and blocking

Each rule has a default severity. Errors block. Warnings are shown and block only with `--strict`. Info never blocks. The split follows one question: can the rule be wrong? A provider-format token or a conflict marker is almost never a false positive, so it is an error. A `print` call, a TODO or a random-looking string is often intentional, so it is a warning. Teams that disagree change it per rule in the config.

## Secret detection

Three rules, from most to least certain. Each one exists because the others miss something.

### PF001: known formats (error)

Many providers give their credentials a recognisable shape: a fixed prefix, a fixed alphabet and a fixed length. A regular expression for such a format is close to a proof. A string that starts with a provider's prefix and continues with exactly the right number of characters from the right alphabet is that provider's credential, or a deliberate imitation.

This is the only secret rule that runs everywhere, including test files and lockfiles, because a real provider token is a problem wherever it is. Private key headers and passwords embedded in URLs are handled here as well.

Its limit is that it only knows the formats in its table.

### PF002: credential assignments (error)

Most secrets have no recognisable format: a database password, an internal API key. What gives them away is the name they are assigned to. The rule finds `name = "value"` shapes (also `:`, `=>`, `:=`, and unquoted values in `.env`, YAML, INI and similar files) and reports the pair when the name says "credential" and the value looks like one.

Both halves are needed to stay quiet:

- **The name** is split into words first, so `apiKey`, `API_KEY` and `api-key` match while `tokenizer` does not. A credential word followed by a metadata word (`password_min_length`, `token_ttl_seconds`, `secret_name`) describes a credential and is skipped.
- **The value** must not be a placeholder (see below), a number, a URL or path, or plain words.

The rule skips lockfiles and test paths. Fixtures are full of dummy credentials, and reporting them teaches people to ignore the rule.

### PF003: entropy (warning)

The last net catches generated key material that has neither a known format nor a telling name. This is where most scanners produce most of their noise, because the obvious measure is not enough.

Shannon entropy measures how evenly a string uses its characters. Random base64 scores about 4.5 to 6 bits per character. The trouble is that long identifiers score nearly as high: `getUserProfileSettingsFromDatabaseV2` is around 4.1. No threshold separates the two groups cleanly, and wherever the line is drawn, real code lands on the wrong side.

A second signal does separate them: how often neighbouring characters change class (lowercase, uppercase, digit, symbol). Random text changes class about 60% of the time. Names written by people change at word boundaries only, about 35% of the time. The rule requires both:

- length between 32 and 100 characters,
- entropy of at least 4.3 bits per character,
- a class change between at least 45% of neighbouring characters,
- at least one lowercase letter, one uppercase letter and one digit,
- not purely hexadecimal.

Hex strings are excluded because a bare hex string is a digest, a commit ID or an identifier far more often than a secret. A hex credential is still caught by PF002 when its name gives it away.

The rule also stays silent when the line itself explains the string (`integrity`, `sha256`, `checksum`, `uuid`, `base64`, `data:` and similar words), in lockfiles, in test paths and in generated file types such as source maps and minified bundles.

It is a warning, not an error, because it is a guess. The thresholds were chosen from a small experiment with random strings and identifier-like strings before the benchmark existed.

### Why regex and entropy together

- Regex alone is precise but only finds formats someone has written down.
- Entropy alone finds unknown formats but cannot tell a key from a hash, a UUID or an identifier, and drowns the user in lockfile noise.
- The assignment rule covers the large middle ground of secrets that are short, human-chosen or oddly formatted, where neither of the others works.

The three are layered, not summed. When two rules match the same span, the more specific one reports it and the other stays silent, so one leaked key is one finding.

### Placeholders

`is_placeholder` is the main defence against false positives and is shared by PF001 and PF002. A value is not a secret if it is:

- a common development value (`password`, `admin`, `postgres`, ...),
- a template or variable reference (`${VAR}`, `{{ key }}`, `<your-key>`, `%s`, `$TOKEN`),
- built around a placeholder word (`example`, `changeme`, `dummy`, `your`, `xxxx`, ...),
- a run of one repeated character or a keyboard sequence such as `123456`,
- long but low in entropy (below 2.5 bits per character at 12 or more characters).

The reasoning is that a secret is generated and a placeholder is typed. Typed strings are regular; generated ones are not.

### Redaction

A tool that finds a secret must not spread it. Every snippet in every output format shows the first four characters of the secret followed by `****`. Terminal scrollback, CI logs and SARIF uploads are all places a full secret would leak a second time. Four characters are enough to recognise which key it is.

## The other rules

- **PF004 debugger statements, PF005 debug output.** Patterns are grouped by file extension, because `print(` is debugging in Python and nothing special elsewhere. Full-line comments are skipped. A match inside a string literal that opens on the same line is skipped too: tests and error messages quote code. Which characters open a string depends on the file type (`rules/lexing.py`): Rust and the C family only treat `"` as a string quote, since `'` also starts a lifetime or a character, and prose files have no quotes at all, since an apostrophe there is punctuation.
- **PF006 TODO comments.** The marker must lead the comment or be written as a label (`TODO:`, `FIXME(name)`). A comment that only mentions the word is prose. This is the convention pylint and ESLint use. Comment syntax inside a string literal is not a comment, so a test that quotes `# TODO: ...` as sample input is left alone.
- **PF007 large files, PF008 binary files.** Sizes come from git (`cat-file --batch-check`) for staged content, not from the working tree, so the check sees what will be committed. Common asset types (images, fonts) are allowed as binaries.
- **PF009 conflict markers.** `<<<<<<<` and `>>>>>>>` at the start of a line are reported. A bare `=======` is reported only if the same file also adds one of the others, because it is also a Markdown and reStructuredText heading underline.
- **PF010 missing tests.** A new source file is matched against the test files in the same change by normalised name (`cart.py` matches `test_cart.py`, `cart_test.go`, `Cart.spec.ts`). It is a warning: the rule cannot know that an existing test already covers the file.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | The change passed. |
| `1` | A blocking finding was reported. |
| `2` | preflight could not do its job. |

A hook or a CI job has only the exit code to go on, and it needs to tell two very different failures apart. "Your change has a problem" should stop the commit and show the report. "The tool is broken or misconfigured" should be fixed by whoever owns the setup, and must never be mistaken for a clean bill of health or for a finding.

Three decisions follow from that:

- **An invalid config is exit 2, never a silent fallback to defaults.** A typo in a rule ID that quietly disabled nothing, or everything, would be discovered months later.
- **An unhandled exception is exit 2.** Python's default for a crash is 1, which callers would read as "blocking findings". `cli.main` catches everything and converts it, with a traceback when `PREFLIGHT_DEBUG` is set.
- **`pr-summary` exits 0 even when the change has blocking findings.** It drafts text; `check` gates. The findings appear in the checklist.

## Output formats

- **Terminal.** Grouped by file, one finding per block with line, severity, rule ID, message, snippet and fix. The frame is ASCII so it survives any console encoding.
- **JSON.** A stable shape with a `schema_version` that changes only when a field is removed or changes meaning. Non-ASCII characters are escaped, so the output is valid in any pipe.
- **SARIF 2.1.0.** For GitHub Code Scanning. All rules are listed in the driver even when they did not fire, so the UI can describe them. Paths are relative URIs under `%SRCROOT%`. Each result has a partial fingerprint built from the rule, the path and the snippet but not the line number, so an alert keeps its identity when unrelated edits move it.

`--output` exists because shell redirection is not portable: PowerShell re-encodes redirected output, which corrupts JSON and SARIF. Files are always written as UTF-8 with LF.

## Cross-platform behaviour

- Paths inside the program are git's forward-slash paths and are compared with `PurePosixPath`. `pathlib.Path` is used only for real file system access.
- Git output is decoded as UTF-8 explicitly. Standard output uses replacement for characters the console cannot encode, instead of crashing halfway through a report.
- The pre-commit hook is a POSIX shell script on every platform, because git runs hooks through `sh` on Windows too. It is written with LF endings; a carriage return after `#!/bin/sh` makes a hook unrunnable.
- The hooks directory is asked from git (`rev-parse --git-path hooks`), which is correct for linked worktrees and for `core.hooksPath`.

## Testing

- **Parser tests** use handwritten diffs for each edge case, and a second set that creates real repositories and parses what the installed git actually prints. The second set found a bug the first could not: git appends a tab after a quoted path on `---`/`+++` lines.
- **Rule tests** always pair lines that must be reported with similar lines that must not.
- **CLI tests** run in-process for speed, and the end-to-end tests start `python -m preflight` as a child process in temporary repositories to check exit codes and streams as a hook would see them.
- **No test contains a token-shaped literal.** GitHub push protection scans every commit, so fake credentials are assembled at run time by `tests/tokens.py`. `CONTRIBUTING.md` describes the rule.
- preflight is run on its own staged diff before each commit. That is how two false positives were found and fixed during development: debugger calls inside string literals, and comments that mention TODO markers. Checking the whole history at the end (`preflight check --branch <first commit>`) found a third, TODO markers quoted inside string literals, which accounted for all 38 warnings of that run.

## The benchmark

The claim "few false positives" is cheap to make, so the repository contains the means to check it: a labelled dataset, a runner, and the published results in [benchmark/RESULTS.md](benchmark/RESULTS.md). This section says how it was built, in what order, and how far the numbers can be trusted.

### What is measured

Secret detection in pre-commit mode, and nothing else. The other rules (debug leftovers, TODO comments, file size, conflict markers, missing tests) have no comparable counterpart in a secret scanner and are not part of it.

The dataset (`benchmark/cases.toml`) has 107 cases. Each case is one diff: a file that a change adds, or modifies in two cases. Every case has a label:

- **secret** (47 cases): the change adds a credential that would have to be rotated if the commit were pushed. Provider tokens, private keys, passwords in URLs, generated values assigned to credential-like names, and credentials with no telling name at all.
- **benign** (60 cases): nothing in the change is a live credential, however much it looks like one. Placeholders, references to secrets stored elsewhere, lockfile hashes, encoded blobs, public keys, random-looking identifiers, test fixtures, and ordinary code that talks about passwords.

### How the tools are run

`benchmark/workspace.py` creates one temporary repository and stages every case in its own directory (`c001/`, `c002/`, ...), keeping the file name the case specifies. The name matters, because scanners treat `package-lock.json` or `tests/` differently from source files. Each tool then checks the staged changes once:

| Tool | Command | Notes |
| --- | --- | --- |
| git-preflight | `preflight check --format json` | No config file in the repository, so defaults apply. |
| detect-secrets | `detect-secrets scan --no-verify` | Scans the tracked files, which are exactly the staged ones. |
| gitleaks | `gitleaks protect --staged`, or `gitleaks git --pre-commit --staged` on newer releases | Its pre-commit mode. |

Each tool uses its default rules: no custom patterns, no allowlists, no baseline. A tool that is not installed is skipped and listed as skipped.

A case counts as flagged when a tool reports at least one secret in its file. Scoring whole cases, not findings, keeps tools comparable that split their reports differently. From that follow the usual numbers: precision (of the flagged cases, how many hold a secret), recall (of the secrets, how many were flagged) and F1.

preflight appears twice. "Blocking findings" counts only errors (PF001 and PF002), which is what stops a commit. "All findings" also counts PF003 warnings. Publishing only the first would hide the false alarms of the entropy rule; publishing only the second would misstate what a developer is actually stopped by.

### Fake secrets

The dataset file contains no credential-shaped string. It stores templates such as `%%github_token%%`, and `benchmark/generate.py` builds the values when the file is loaded, from a prefix and a deterministic pseudo-random body. The values are identical on every run and every machine, and the run reports a fingerprint of the rendered dataset so that results from different checkouts can be compared. A test scans the raw file with preflight's own token patterns to make sure it stays free of literals.

### The order in which things happened

This matters more than the numbers, so it is stated exactly.

1. The rules and their thresholds were written first. The entropy thresholds came from a small experiment with random strings and identifier-like strings, before any benchmark case existed.
2. The dataset was written afterwards, by the same author, and every label was fixed before any tool was run on it.
3. The first complete run produced the numbers that are published for preflight. **No rule, pattern, threshold or label was changed after seeing them.** The six secrets preflight misses are still missed.
4. One thing was changed after the first run, and it concerns the competitor. detect-secrets verifies candidates online by default and drops those the provider rejects. All credentials in the dataset are synthetic, so it correctly dropped several and was scored as having missed them. It now runs with `--no-verify`. That moved it from 35 to 37 secrets found (recall 74.5% to 78.7%) and from 14 to 15 benign cases flagged (precision 71.4% to 71.2%).
5. While the dataset file was being committed, preflight's own pre-commit check ran over the raw template file and reported template lines, for example an `api_key` assignment whose value is the template `%%random(32)%%`. Nothing was changed in response except that the file was added to this repository's ignore list. Those reports were about templates, not about the rendered cases the benchmark scores.
6. gitleaks was added last. It was not installed when the first results were published, so it was first listed as skipped. Its first run, on the unchanged dataset, found 34 of 47 secrets and flagged one benign case.
7. That run exposed an error in the dataset, which was then corrected. gitleaks missed the Anthropic key, and probing every token generator on its own showed that two of them did not produce the real shape: Anthropic keys end in `AA`, and OpenAI project keys have 74 characters on each side of their marker. The fakes had neither. preflight's patterns are looser and matched them anyway, so these were cases only preflight could get right. The generators now produce the real shapes and a test pins them. gitleaks went from 34 to 35 secrets found (recall 72.3% to 74.5%); the numbers of preflight and detect-secrets did not change. No label and no rule was touched.

If a rule is tuned against these cases in the future, the change and the numbers before and after belong in this section.

### What the results do and do not show

On this dataset preflight blocks 41 of 47 secrets and none of the 60 benign cases. gitleaks 8.30.1 finds 35 secrets and flags one benign case. detect-secrets 1.5.0 finds 37 secrets and flags 15 benign cases. The details, case by case, are in `benchmark/RESULTS.md`.

Reasons to read those numbers with care:

- **The author of the rules chose the cases.** That is the largest weakness. It is easy to pick cases, without meaning to, that one's own tool handles. Cases expected to defeat preflight were included on purpose (a PHP `define` call, a .NET connection string, `curl -u`, a bearer header, a Basic authorization header), and they do defeat it. A dataset assembled by someone else would be better evidence.
- **Provider-token recall is close to circular.** The token generators are the same builders the unit tests use, so the 23 provider-format cases exercise patterns that were written for exactly those formats. Finding 23 of 23 shows the patterns work on their own definition of a token, not on tokens collected in the wild.
- **The dataset is small.** With 47 secrets, one case is worth about two points of recall. Differences of a few points mean nothing.
- **The content is synthetic and tidy.** Each case is a short file with one thing in it. Real diffs are larger and messier, and both false positives and misses are likelier there.
- **Only defaults are measured.** detect-secrets is designed to be used with a baseline file that is audited once, after which its false positives stop recurring. The benchmark measures what a tool reports on first contact, which is where this project competes, but it is not how a team that has adopted detect-secrets experiences it.
- **The fakes are only as good as the author's knowledge of each format.** Step 7 above is one such error that was caught, and only because a second tool disagreed. Other generators may differ from real tokens in ways that no tool in this comparison notices.
- **One version of each tool.** Results are tied to the versions in the results file.
- **Diff-awareness is not measured at all.** Every tool sees only new content in this setup. The property that preflight ignores old problems in a touched file, which is the reason for its design, is covered by the test suite and not by these numbers.

Where the other tools do better: gitleaks finds the bearer token in a `curl` header (`curl-bearer-header`), which preflight does not report at all, and it flags one benign case where preflight's warnings flag three, so on precision it sits between preflight's two rows. detect-secrets finds the unnamed HMAC key (`hmac-key-unnamed-python`), which preflight reports only as a warning, so it is not among the findings that block. And the three false alarms that preflight's warnings produce (a public JWKS, a Stripe publishable key, a reCAPTCHA site key) show the limit of the entropy rule: a public identifier can be as random as a secret.

### What preflight misses, and why

| Case | Why it is missed |
| --- | --- |
| `php-define-password` | The credential name and its value are two arguments of a call, not an assignment. |
| `csharp-connection-string` | `Password=...;` sits inside a larger quoted string, so the value is not the whole literal. |
| `curl-bearer-header`, `basic-auth-header-js` | The secret follows `Bearer` or `Basic` inside a header string, with no assignment and extra characters around it. |
| `curl-basic-auth` | `user:password` after `-u` has neither a name nor a known format. |
| `hmac-key-unnamed-python` | No telling name and no known format; only the entropy rule sees it, as a warning. |

These are recorded as known gaps, not fixed, so that the published numbers stay a measurement of rules that were written without the dataset in view.

### Reproducing it

```console
pip install -e ".[dev,bench]"
python -m benchmark            # print the summary
python -m benchmark --write    # regenerate benchmark/RESULTS.md
```

A test compares preflight's rows in `benchmark/RESULTS.md` with a fresh run and fails when they differ, so a change to a rule or to the dataset cannot be merged with stale results.

## Known limitations

- Secrets already in history are out of scope.
- `--all` and `--unstaged` do not see untracked files.
- Combined diffs of unmerged paths are skipped.
- Multi-line strings and block comments are not tracked across lines. A debug call or a TODO marker on a line inside a triple-quoted string is still reported, because the string opened on an earlier line.
- A password made of ordinary words without a telling name is not detected. Neither is a bare hex secret without one.
- PF002 and PF003 skip test paths and lockfiles, so an unknown-format secret pasted into a test is missed.
- A quoted base64 blob of 32 to 100 characters with no explaining word on the line can be a PF003 false positive.
- SARIF output is tested structurally against the fields GitHub requires. It has not been validated against the official JSON schema with an external validator.
