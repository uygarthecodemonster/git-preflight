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

Most secrets have no recognisable format: a database password, an internal API key. What gives them away is the name they are assigned to. The rule finds `name = "value"` shapes (also `:`, `=>`, `:=`, and unquoted values in `.env`, YAML, INI, shell and similar files, and in templates of them such as `config.yml.example`) and reports the pair when the name says "credential" and the value looks like one. In a shell command, `NAME=value` with nothing around the `=` may be followed by more of the command (`PGPASSWORD=… psql`). The same name and value checks apply to URL query and form parameters (`?access_token=…`). An HTTP `Authorization` value has no name to go by, so it is judged by its scheme: a `Basic` value must decode to `user:password`, a `Bearer` value must be long and mix letters and digits.

Both halves are needed to stay quiet:

- **The name** is split into words first, so `apiKey`, `API_KEY` and `api-key` match while `tokenizer` does not. A credential word may carry a number (`password2`) or end a name written as one word (`pgpassword`, `apitoken`). A credential word followed by a metadata word (`password_min_length`, `token_ttl_seconds`, `secret_name`) describes a credential and is skipped.
- **The value** must not be a placeholder (see below), a number, a URL or path, plain words, or text with letters outside ASCII, which marks a translation.

A name that sits inside a string literal is text, not a name: in `log("password: ") + str(x)` nothing is assigned.

The rule skips lockfiles, and test paths unless `--include-tests` is given. Fixtures are full of dummy credentials, and reporting them teaches people to ignore the rule.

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

The rule also stays silent when the line itself explains the string (`integrity`, `sha256`, `checksum`, `uuid`, `base64`, `data:` and similar words), in lockfiles, in test paths (unless `--include-tests` is given) and in generated file types such as source maps and minified bundles.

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

A snippet masks everything sensitive on its line, not only what its own rule matched: the tokens of PF001, the named values of PF002, the random strings of PF003, and the addresses, phone numbers and IBANs of PF011. Otherwise a warning about an email address would print the password next to it in full.

## The other rules

- **PF004 debugger statements, PF005 debug output.** Patterns are grouped by file extension, because `print(` is debugging in Python and nothing special elsewhere. Full-line comments are skipped. A match inside a string literal that opens on the same line is skipped too: tests and error messages quote code. Which characters open a string depends on the file type (`rules/lexing.py`): Rust and the C family only treat `"` as a string quote, since `'` also starts a lifetime or a character, and prose files have no quotes at all, since an apostrophe there is punctuation.
- **PF006 TODO comments.** The marker must lead the comment or be written as a label (`TODO:`, `FIXME(name)`). A comment that only mentions the word is prose. This is the convention pylint and ESLint use. Comment syntax inside a string literal is not a comment, so a test that quotes `# TODO: ...` as sample input is left alone.
- **PF007 large files, PF008 binary files.** Sizes come from git (`cat-file --batch-check`) for staged content, not from the working tree, so the check sees what will be committed. Common asset types (images, fonts) are allowed as binaries.
- **PF009 conflict markers.** `<<<<<<<` and `>>>>>>>` at the start of a line are reported. A bare `=======` is reported only if the same file also adds one of the others, because it is also a Markdown and reStructuredText heading underline.
- **PF010 missing tests.** A new source file is matched against the test files in the same change by normalised name (`cart.py` matches `test_cart.py`, `cart_test.go`, `Cart.spec.ts`). It is a warning: the rule cannot know that an existing test already covers the file.
- **PF011 personal data.** Email addresses, phone numbers in international format (`+31 …`) and IBANs. Once pushed, they are in every clone and in history. It is a warning, because only the author can tell a team's public contact address from a customer's: like every warning it blocks only with `--strict`, and setting it to `info` makes it never block. Documentation values are skipped: the reserved domains (`example.com`, `.test`, `.invalid` and the like), no-reply and bounce addresses, placeholder names such as `you@`, ssh remotes (`git@host:`), the user and password of a URL (`https://user:password@host`, which PF001 judges), `@` used as the matrix operator in Python code, file names like `logo@2x.png`, phone numbers that are digit runs or North America's fictional 555-01xx range, and the example IBANs that banks publish. An IBAN must have its country's length and valid check digits. Matched values are redacted in the report, as secrets are, so that a CI log does not repeat them. The rule is not a secret rule, so the secret benchmarks ignore it.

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
3. The first complete run produced the numbers that are published for preflight. **No rule, pattern, threshold or label was changed after seeing them.** Of the six secrets preflight missed then, five are still missed; step 8 says why the sixth is not.
4. One thing was changed after the first run, and it concerns the competitor. detect-secrets verifies candidates online by default and drops those the provider rejects. All credentials in the dataset are synthetic, so it correctly dropped several and was scored as having missed them. It now runs with `--no-verify`. That moved it from 35 to 37 secrets found (recall 74.5% to 78.7%) and from 14 to 15 benign cases flagged (precision 71.4% to 71.2%).
5. While the dataset file was being committed, preflight's own pre-commit check ran over the raw template file and reported template lines, for example an `api_key` assignment whose value is the template `%%random(32)%%`. Nothing was changed in response except that the file was added to this repository's ignore list. Those reports were about templates, not about the rendered cases the benchmark scores.
6. gitleaks was added last. It was not installed when the first results were published, so it was first listed as skipped. Its first run, on the unchanged dataset, found 34 of 47 secrets and flagged one benign case.
7. That run exposed an error in the dataset, which was then corrected. gitleaks missed the Anthropic key, and probing every token generator on its own showed that two of them did not produce the real shape: Anthropic keys end in `AA`, and OpenAI project keys have 74 characters on each side of their marker. The fakes had neither. preflight's patterns are looser and matched them anyway, so these were cases only preflight could get right. The generators now produce the real shapes and a test pins them. gitleaks went from 34 to 35 secrets found (recall 72.3% to 74.5%); the numbers of preflight and detect-secrets did not change. No label and no rule was touched.

8. The rules were changed later, while tuning on the training split of CredData (see [Tuning on CredData](#tuning-on-creddata)), not on these cases. One of those changes, reading the value of `Basic` and `Bearer` authorization headers, also catches the bearer token in a `curl` header here (`curl-bearer-header`). Blocking findings went from 41 to 42 of 47 secrets (recall 87.2% to 89.4%) and all findings from 42 to 43 (recall 89.4% to 91.5%, precision 93.3% to 93.5%), with no new false alarm. `basic-auth-header-js` is still missed: preflight reads a `Basic` value only when it decodes to `user:password`, as a real one does, and the fake in this case is random base64. Making that fake realistic would change the dataset in preflight's favour, so it was left as it is.

If a rule is tuned against these cases in the future, the change and the numbers before and after belong in this section.

### What the results do and do not show

On this dataset preflight blocks 42 of 47 secrets and none of the 60 benign cases. gitleaks 8.30.1 finds 35 secrets and flags one benign case. detect-secrets 1.5.0 finds 37 secrets and flags 15 benign cases. The details, case by case, are in `benchmark/RESULTS.md`.

Reasons to read those numbers with care:

- **The author of the rules chose the cases.** That is the largest weakness. It is easy to pick cases, without meaning to, that one's own tool handles. Cases expected to defeat preflight were included on purpose (a PHP `define` call, a .NET connection string, `curl -u`, a bearer header, a Basic authorization header), and they did defeat it. All but the bearer header still do (step 8). A dataset assembled by someone else would be better evidence.
- **Provider-token recall is close to circular.** The token generators are the same builders the unit tests use, so the 23 provider-format cases exercise patterns that were written for exactly those formats. Finding 23 of 23 shows the patterns work on their own definition of a token, not on tokens collected in the wild.
- **The dataset is small.** With 47 secrets, one case is worth about two points of recall. Differences of a few points mean nothing.
- **The content is synthetic and tidy.** Each case is a short file with one thing in it. Real diffs are larger and messier, and both false positives and misses are likelier there.
- **Only defaults are measured.** detect-secrets is designed to be used with a baseline file that is audited once, after which its false positives stop recurring. The benchmark measures what a tool reports on first contact, which is where this project competes, but it is not how a team that has adopted detect-secrets experiences it.
- **The fakes are only as good as the author's knowledge of each format.** Step 7 above is one such error that was caught, and only because a second tool disagreed. Other generators may differ from real tokens in ways that no tool in this comparison notices.
- **One version of each tool.** Results are tied to the versions in the results file.
- **Diff-awareness is not measured at all.** Every tool sees only new content in this setup. The property that preflight ignores old problems in a touched file, which is the reason for its design, is covered by the test suite and not by these numbers.

Where the other tools do better: gitleaks finds no secret here that preflight's blocking findings miss (before step 8 it found the bearer token in a `curl` header, which preflight did not), and it flags one benign case where preflight's warnings flag three, so on precision it sits between preflight's two rows. detect-secrets finds the unnamed HMAC key (`hmac-key-unnamed-python`), which preflight reports only as a warning, so it is not among the findings that block. And the three false alarms that preflight's warnings produce (a public JWKS, a Stripe publishable key, a reCAPTCHA site key) show the limit of the entropy rule: a public identifier can be as random as a secret.

### What preflight misses, and why

| Case | Why it is missed |
| --- | --- |
| `php-define-password` | The credential name and its value are two arguments of a call, not an assignment. |
| `csharp-connection-string` | `Password=...;` sits inside a larger quoted string, so the value is not the whole literal. |
| `basic-auth-header-js` | The value after `Basic` is random base64 that does not decode to `user:password`, which is what preflight checks for (step 8). |
| `curl-basic-auth` | `user:password` after `-u` has neither a name nor a known format. |
| `hmac-key-unnamed-python` | No telling name and no known format; only the entropy rule sees it, as a warning. |

These are recorded as known gaps and were not fixed against this dataset, so that the published numbers stay a measurement of rules that were written without the dataset in view. The one change that reached a case here came from CredData (step 8).

### Reproducing it

```console
pip install -e ".[dev,bench]"
python -m benchmark            # print the summary
python -m benchmark --write    # regenerate benchmark/RESULTS.md
```

A test compares preflight's rows in `benchmark/RESULTS.md` with a fresh run and fails when they differ, so a change to a rule or to the dataset cannot be merged with stale results.

## The external benchmark: CredData

The synthetic benchmark has one weakness that no amount of care removes: the author of the rules chose its cases. So the same tools are also measured on a dataset this project had no part in. The results are in [benchmark/RESULTS-CREDDATA.md](benchmark/RESULTS-CREDDATA.md). They are much less favourable to preflight, and this section explains how they were produced and how to read them.

### The datasets that were considered

| Dataset | Licence and access | Used |
| --- | --- | --- |
| [CredData](https://github.com/Samsung/CredData) (J. Yun et al., Samsung, 2021) | The repository, with its labels and scripts, is under Apache-2.0. Each file of the dataset stays under the licence of the project it came from; the projects were filtered by licence when the dataset was built. Anyone can generate it with the `download_data.py` script, which fetches 337 repositories at pinned commits. | Yes |
| [SecretBench](https://github.com/setu1421/SecretBench) (S. K. Basak et al., MSR 2023) | The repository is under MIT, but it holds no data. The 97,479 labelled candidates and the files are in Google BigQuery and Cloud Storage. Access is given by the authors, by email address, after a data protection agreement is signed with them. | No |

Using SecretBench takes three things that only a person can do: write to the authors named in its README, sign their agreement, and have a Google Cloud account for the queries and downloads. Its comparative study is still cited below, because it is the best published measurement of gitleaks.

### What CredData is

Files from public GitHub repositories in which several scanners reported something, with every reported line reviewed by a person and labelled: `T` for a line that looks like a real credential, `F` for a false positive, `X` for a test value, an example or a placeholder. The revision used here has 68,100 labelled rows in 11,030 files, 15,757 of them `T`.

The credentials are leaks from real projects. When the dataset is generated, the script replaces each labelled value by a look-alike of the same shape and scrambles file and directory names. The files otherwise keep their content. For that reason nothing of the dataset is in this repository, and it never may be:

- The dataset is generated outside the repository, and the benchmark takes its location as an argument.
- `.gitignore` lists the usual directory names anyway, in case a copy ends up inside.
- The benchmark keeps only the position of each finding: file, line, tool. It never stores or prints matched text.
- The results file holds counts and rates. A test fails if a dataset path or a token-shaped string appears in it.

### The conversion

Each labelled file becomes a "new file added" change. The file is copied, byte for byte, into a throwaway repository under its dataset path and staged, nothing is committed, and each tool checks what is staged with the commands of the synthetic benchmark. Line numbers in a finding are therefore the line numbers the labels use. A test checks that all three tools number lines the same way.

The dataset is about one gigabyte, so the files are staged in batches of up to 8 MB: 131 in the published run, which stages each split on its own. Each batch is one staged change.

Two scores are computed from the same findings:

- **By file**, which is the scoring of the synthetic benchmark. A file is a secret case if it has at least one line labelled `T`, and it is flagged if a tool reports at least one secret in it.
- **By line**, which is how CredData's maintainers count. A labelled credential is found when a report touches its line range. A report is true when it touches a labelled credential. Rows that label two values on the same line count once, so there are 15,270 labelled credentials.

`F` and `X` both count as "not a credential", as in CredData's own benchmark.

### Limits of the conversion and of the comparison

- **Recall is measured against what other scanners found.** The labels were made by reviewing the reports of a set of scanners that included gitleaks and detect-secrets and did not include preflight. A credential that none of them reported has no label. This favours the tools that helped build the dataset, and it cannot be corrected from the outside.
- **A report on an unlabelled line is ambiguous.** It may be a false positive, or a real credential nobody labelled. Precision counts it as wrong. The results file also gives precision on labelled lines only, and both numbers of reports, so the size of the assumption is visible: 80 of preflight's 3,110 blocking reports are on unlabelled lines, 235 of gitleaks's 8,326, and 6,879 of detect-secrets's 14,213.
- **One repository dominates.** It holds 5,161 of the 15,270 labelled credentials, nearly all in test directories. The overall figures mostly say how a tool does on that one project. The results file repeats the line scores without it.
- **The labels follow the rules of CredData's companion scanner.** The categories are that scanner's rule names, and some are not credentials in the sense preflight uses: 2,428 of the labelled lines are in the category "UUID", which preflight deliberately treats as an identifier.
- **Test directories are labelled as real.** CredData's first labelling rule is that a credential in a test or example directory counts as true. preflight's two generic rules skip test paths on purpose, because in a check that runs before every commit, fixtures are the main source of false alarms. Two thirds of the labelled credentials (10,430) are in test directories. This is a difference in what the tools are for. The results file splits the scores by it, and also scores preflight with `--include-tests`, the opt-in flag that makes the two rules check test paths too.
- **File names are scrambled.** A file arrives as `<id>.<extension>` in a directory named after telling words of its original path. Heuristics that look at file names cannot work: a lockfile is no longer called `package-lock.json`, a `.env` file is no longer called `.env`. This affects every tool, preflight's lockfile and test-file handling included.
- **Values are look-alikes.** A replaced value keeps its length and character set, not necessarily a provider's checksum or internal structure. A tool that validates structure can miss a value it would have found in the original.
- **Whole files, not diffs.** Staging a whole file as new is the worst case for a diff-aware tool and says nothing about its main property. The files are also the ones where some scanner reported something, which is not what a typical commit looks like.
- **Seven files are missing, removed by antivirus.** The tools ran on Windows, on a copy of the dataset generated on Linux. Microsoft Defender quarantined six files while the copy was made, and a seventh the first time a later run read it; Python then got "Invalid argument" for that path. Defender's detection history names all seven, from two repositories of the tuning split: five are tagged as hacking tools or virus tools (scripts for pass-the-hash attacks, BloodHound, a PowerShell scanner) and two as downloader or trojan scripts. The cause is not the path length or names that differ only in case: the dataset's paths are short, and no two of them differ only in case. Two of the seven files hold labelled credentials. They are left out for every tool, before and after tuning alike. An exclusion for the dataset directory would have brought them back, but turning off antivirus for a gigabyte of code downloaded from the internet is the wrong trade for a benchmark, so none was added. The first results were produced with six files missing and the later ones with seven; the before-and-after comparison scores both runs on the same 11,023 files.
- **Speed is not measured, and it differs.** On one 32 MB batch, timed alone, gitleaks took 8 seconds, detect-secrets 34 and preflight 68. The first attempt at a full run was stopped because preflight was approaching the five minute limit that the synthetic benchmark uses for each tool. The limit for a CredData batch was raised to an hour and the batches were made smaller, so that slowness would not be scored as missed credentials. No scores had been computed at that point.

### Comparison with published figures

| Source | Dataset | gitleaks precision | gitleaks recall | detect-secrets precision | detect-secrets recall |
| --- | --- | --- | --- | --- | --- |
| This benchmark, by line | CredData, revision `13b8deb` (2026) | 83.6% | 45.9% | 28.6% | 23.1% |
| CredData README, table dated April 2022 | CredData as of 2022 | 52.6% | 24.4% | 14.2% | 38.1% |
| Basak et al., ESEM 2023 (abstract) | SecretBench | 46% | 88% | not in the abstract | not in the abstract |

The first two rows are not the same measurement, and the difference between them should not be read as a change in the tools alone:

- The dataset grew. The 2022 table counts 4,583 credential lines; the revision used here has more than three times as many, including the repository that now holds a third of them.
- The tool versions are years apart. The maintainers' harness calls gitleaks as `gitleaks --no-git -p <dir>`, the command line of an earlier generation of the tool.
- They scan a directory. This benchmark stages files and uses each tool's pre-commit mode.
- Their harness matches reports to labels in its own way; this one is described above.

The published numbers are quoted so that a reader can place these results, not to claim agreement with them. The third row is a different dataset altogether: S. K. Basak, J. Cox, B. Reaves and L. Williams, *A Comparative Study of Software Secrets Reporting by Secret Detection Tools*, ESEM 2023, [arXiv:2307.00714](https://arxiv.org/abs/2307.00714).

### What the results show

The figures to quote are those of the held-out split, which nobody looked at while the rules were tuned. There, by labelled line, preflight's blocking findings reach 83.9% precision and 17.5% recall. gitleaks reaches 80.4% and 20.1%, detect-secrets 31.3% and 30.9%. With `--include-tests`, preflight reaches 88.4% and 30.4%.

- **Tuning did little for files it had not seen.** On the held-out split, blocking precision went from 84.6% to 83.9% and recall from 16.9% to 17.5%. On the tuning split, where the changes were developed, precision went from 79.6% to 88.0%, mostly because reports on lines labelled "not a credential" fell from 432 to 255. On the held-out split such reports rose from 55 to 64: the kinds of false report that were removed were rare there, and the new detections added a few of their own.
- **On the whole dataset gitleaks finds far more.** Over all files, which includes the tuning split, preflight finds 18.0% of the labelled credentials and gitleaks 45.9%. Most of the difference is one repository: without it, gitleaks finds 21.7%, preflight 19.3% and detect-secrets 34.5%.
- **Against detect-secrets**, preflight reports a fifth as much and is right far more often, but finds fewer credentials.
- **Test directories decide much of the comparison.** CredData counts a credential in a test as real. By default preflight finds 13.0% there, which is what its format rules find. With `--include-tests` it finds 27.0% in test directories at 91.4% precision. Outside test directories it finds 28.7% by default, gitleaks 21.8% and detect-secrets 32.1%.
- **By category**, preflight finds all 1,193 private keys, 98% of the JSON Web Tokens and 85% of the credentials in URLs, of which gitleaks finds none. It finds between 5% and 13% of what is labelled as a generic key, password or secret, where gitleaks finds 86% of the keys and 79% of the secrets and detect-secrets 61% of the passwords.

The last point is still the real weakness: credentials that have no provider format and are recognised by their name and value. The synthetic benchmark did not show it, because its author wrote the generic cases with preflight's idea of a generic credential in mind. Tuning on CredData did not change that picture.

### The order in which things happened, and the held-out split

1. The rules were not changed for the first run. The version measured there is the one measured in the synthetic benchmark.
2. The tools were first run on single batches to time them, and two full runs were started and stopped before they finished: one by mistake, one because of the time limit described above. No score was computed from any of them.
3. The scoring, the split by test directories and the held-out split were written before the first complete run.
4. The table without the largest repository was added after the first results were seen. It changes what is reported, not what any tool finds, and the overall figures remain the headline.
5. For the first results, the lines preflight missed were not inspected.
6. After the first results, the rules for named secrets were changed using the tuning split only, and the held-out split was then run once. The next section describes how.

Repositories are assigned to a tuning or a held-out split by a hash of their ID. About one in five is held out: 65 repositories with 2,937 labelled credentials. The results file gives the line scores for both.

Any future change to detection that is motivated by CredData must be developed by looking at the tuning split only. The held-out split is then run once, to report the effect on files nobody looked at, and the change is recorded here with the numbers of both splits before and after. A change that is tried against the held-out split until it scores well has used it up; that would have to be said here too.

### Tuning on CredData

The first results showed that preflight finds few credentials that have no provider format, and that on the tuning split fewer than four in five of its blocking reports were right. The generic rules were then changed in seven commits, each with its numbers on the tuning split in its message.

**What was looked at.** Only the tuning split. A script outside this repository cached the staged diffs of its 8,970 files, ran PF001 to PF003 on them in-process, and wrote the missed lines and the false reports to files next to the dataset. Those were read; the held-out split's were never produced. Its aggregate scores before tuning had been in the results file since the first run, so they were known, but no line of it was looked at. The script reproduced the first run's tuning-split figures exactly, and its view of the default mode was checked once against a real run without `--include-tests`.

**The goal.** More credentials found, with the precision of blocking findings on the tuning split kept at 80% or above. The real target is a pre-commit check people leave switched on, so a change that bought recall with a worse ratio of right to wrong reports than the rule already had was not kept.

**The changes**, with blocking findings in the default mode on the tuning split, by labelled line:

| Commit | Change | Precision | Recall |
| --- | --- | --- | --- |
| — | Before tuning | 79.6% | 16.4% |
| `fix(rules): ignore translated text and action names in PF002` | A value with non-ASCII letters is text for people: translations of "password" in another language. IAM action names and `.data-api`-style names are words, not secrets. | 84.2% | 16.4% |
| `fix(rules): skip PF002 matches that span two string literals` | In `log("password: ") + str(x)`, the quote after `password: ` closes a string; it does not open a value. | 87.0% | 16.4% |
| `feat(rules): recognise numbered and one-word credential names` | `password1`, `DB_PASS`, `PGPASSWORD`, `apitoken`, `clientsecret`. | 87.0% | 16.4% |
| `feat(rules): report credentials in Basic and Bearer header values` | A Basic value that decodes to `user:password`, or a long Bearer value that mixes letters and digits. | 87.9% | 17.8% |
| `feat(rules): read unquoted values in config templates and .cnf files` | `config.yml.example` is config, `settings.py.example` is code. Also `.cnf`, `.bat` and `.cmd`. | 87.9% | 17.9% |
| `feat(rules): find credentials set inside shell commands` | `PGPASSWORD=… psql`, `docker run -e DB_PASSWORD=…`, `--password=…`. | 88.0% | 18.0% |
| `feat(rules): find credentials in URL query strings` | `?access_token=…`, `&client_secret=…`, `otpauth://…?secret=…`. | 88.0% | 18.1% |

With `--include-tests`, the same changes moved the tuning split from 81.2% precision and 21.3% recall to 89.7% and 28.5%.

**Tried and dropped.** Two changes were measured and not kept:

- Unquoted values in Markdown, reStructuredText and plain text. Their code blocks hold code in any language, so an unquoted right-hand side there is usually an expression. In the default mode the change gained 68 credentials and added 33 false reports, and with `--include-tests` it took precision from 89.5% to 78.2%, through test vectors in `.txt` files of the largest repository.
- Passwords of six or seven characters, without runs like `abc` or `123`. It gained 13 credentials and added 9 false reports, such as `pass_1` and `sha1$$`: values a person typed for the occasion that look no different from a short password.

**Not tried, on purpose.** About 750 of the missed lines on the tuning split have values made only of letters, which PF002 does not report because a value made of words is an identifier or prose far more often than a password. In CredData such values look different from what was committed: each credential is replaced character by character, letters by random letters and digits by random digits. A password that was a word, such as `sunshine`, arrives as random letters such as `qwkfjrpd`. A rule that reported random-looking letters would find CredData's replacements, while the originals were words that nothing tells apart from prose, so it was left alone. Missed lines whose name is not a credential name at all (`id`, `nonce`, `salt`, `Key` in crypto test vectors) were also left alone: they are labelled as credentials by CredData's rules, but preflight treats an identifier as an identifier.

**The held-out run.** After the last rule change the tuning split was run through the real benchmark, at commit `c7d6d29`, to check that it matched the script, and then the held-out split was run once, at commit `85aecb7`. The rules were last changed in `1b711e8`, and nothing under `src/` differs between those three commits. No rule was changed in response to the held-out result. Two bugs found afterwards were fixed later (below); the held-out figures were measured before those fixes and do not include them. The results file reports both splits, with the training split marked as seen during tuning, and names the commit of each run.

| Blocking findings, by line | Before tuning | After |
| --- | --- | --- |
| Tuning split, precision (seen during tuning) | 79.6% | 88.0% |
| Tuning split, recall (seen during tuning) | 16.4% | 18.1% |
| Held-out split, precision | 84.6% | 83.9% |
| Held-out split, recall | 16.9% | 17.5% |

**Two regressions, found after the held-out run and fixed after it.** Comparing the positions before and after showed that the changes also lost credentials preflight used to find: 2 on the tuning split and 8 on the held-out split, against 214 and 27 gained. The two on the tuning split were inspected and had two causes, both in the changes above:

- A value made of letters joined by a colon, such as `kestrel:harbourmaster` under the name `auth_token`, counted as words. The colon had been added as a separator between words for IAM action names (`iam:GetUser`).
- A percent-encoded password in a URL, such as `%C3%B1`, counted as a reference to a batch variable, because `%C3%` has the shape of `%NAME%`. PF001 then skipped the URL.

The held-out losses were not inspected; their categories (six tokens or secrets, two URL credentials) fit the same two causes. The tuning script compared totals per change and never listed the credentials a change lost, which is how both slipped through: each change found more than it lost.

Both were left in when the held-out figures were published, so those figures include them. They were then fixed as ordinary bugs, with unit tests, after the held-out run:

| Commit | Fix | Tuning split, blocking: precision, recall, found |
| --- | --- | --- |
| — | Before the fixes | 88.0%, 18.1%, 2,236 |
| `fd32465` `fix(rules): stop reading colon-joined letters as words in PF002` | A colon joins words only before a capital, as in `service:Action`. | 88.0%, 18.2%, 2,239 |
| `981d3a4` `fix(rules): stop reading percent escapes as batch variables` | A two-digit hex name next to another escape, as in `%C3%B1`, is percent-encoding. | 88.0%, 18.2%, 2,240 |
| `c4f5c87` `fix(rules): skip resource paths and scopes the colon fix exposed` | Found in review: `fd32465` also exposed `classpath:app.key` and `read:org`, which had passed as words. `classpath:` and `file:` now mark a location, and a name ending in `scopes` describes a credential. | 88.0%, 18.2%, 2,240 (one false report fewer) |

The held-out split was not run again, so its figures still describe the rules at `85aecb7`. Running it again now would make it a split that was seen after changes, and the point of holding it out was that it is seen once.

### Reproducing it

Generate the dataset on Linux, as its README requires, outside this repository:

```console
git clone https://github.com/Samsung/CredData
cd CredData
pip install pybase62
python download_data.py --jobs 8
rm -rf tmp
```

`tmp` holds the checkouts with the original, unreplaced values, so remove it. Then, from this repository:

```console
pip install -e ".[dev,bench]"
python -m benchmark --creddata /path/to/CredData --findings /path/to/findings.json --write
```

`--findings` saves the positions of all findings, so the results document can be rendered again without running the tools. That file names dataset files and belongs next to the dataset, not in this repository. The first full run took about 26 minutes with eight batches at a time on a 16-core machine; preflight now runs twice per batch, once with `--include-tests`.

The published results were made one split at a time, and then merged and compared with the positions saved before tuning:

```console
python -m benchmark --creddata /path/to/CredData --split tuning --findings after-tuning.json
python -m benchmark --creddata /path/to/CredData --split held-out --findings after-held-out.json
python -m benchmark --creddata /path/to/CredData --findings after-tuning.json \
    --findings after-held-out.json --before before.json --write
```

## Known limitations

- Secrets already in history are out of scope.
- `--all` and `--unstaged` do not see untracked files.
- Combined diffs of unmerged paths are skipped.
- Multi-line strings and block comments are not tracked across lines. A debug call or a TODO marker on a line inside a triple-quoted string is still reported, because the string opened on an earlier line.
- A password made of ordinary words without a telling name is not detected. Neither is a bare hex secret without one.
- Credentials without a provider format are the weakest area. On CredData, preflight finds between 5% and 13% of the lines labelled as a generic key, password or secret.
- The held-out figures on CredData were measured at `85aecb7`, before two bug fixes to the rules, and have not been measured since (see [Tuning on CredData](#tuning-on-creddata)).
- Large changes are slow. On a 32 MB staged change preflight took about a minute, eight times as long as gitleaks.
- PF002 and PF003 skip test paths and lockfiles by default, so an unknown-format secret pasted into a test is missed unless `--include-tests` is given.
- A quoted base64 blob of 32 to 100 characters with no explaining word on the line can be a PF003 false positive.
- SARIF output is tested structurally against the fields GitHub requires. It has not been validated against the official JSON schema with an external validator.
