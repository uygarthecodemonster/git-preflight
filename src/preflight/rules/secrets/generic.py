"""PF002: literal values assigned to names that say they hold a credential."""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.paths import is_lockfile
from preflight.rules.base import LineRule
from preflight.rules.lexing import string_opener, string_quotes
from preflight.rules.secrets.tokens import find_known_tokens
from preflight.rules.secrets.values import is_placeholder
from preflight.rules.sensitive import redact_line

# <name> <operator> <value>, where the name may be quoted or subscripted
# (``"password": ...``, ``config["token"] = ...``) and may carry a type
# annotation (``password: str = ...``).
_NAME = r"(?P<key>[A-Za-z_][A-Za-z0-9_.-]*)[\"'`]?\]?"
_ANNOTATION = r"(?:\s*:\s*[A-Za-z_][\w.\[\]| ]*?)?"
_OPERATOR = r"\s*(?::=|=>|[:=])\s*"
_QUOTED_VALUE = r"(?P<quote>[\"'`])(?P<quoted>[^\"'`\s]{8,200})(?P=quote)"
_BARE_VALUE = r"(?P<bare>[^\s\"'`,;#]{8,200})(?=\s*(?:[#;].*)?$)"
# ``NAME=value`` with nothing around the ``=`` is how a shell command sets a
# variable or passes an option, so the value may be followed by more of the
# command: ``PGPASSWORD=value psql``, ``-e "DB_PASSWORD=value" \``,
# ``--password=value``.
_COMMAND_VALUE = r"=(?P<command>[^\s\"'`,;#]{8,200})(?=[\s\"'\\]|$)"

_QUOTED_ONLY = re.compile(_NAME + _ANNOTATION + _OPERATOR + _QUOTED_VALUE)
_QUOTED_OR_BARE = re.compile(
    _NAME + _ANNOTATION + f"(?:{_OPERATOR}(?:{_QUOTED_VALUE}|{_BARE_VALUE})|{_COMMAND_VALUE})"
)

# File types where an unquoted right-hand side is a literal, not an expression.
_BARE_VALUE_EXTENSIONS = frozenset(
    {
        ".env", ".ini", ".cfg", ".conf", ".cnf", ".properties", ".yaml", ".yml",
        ".sh", ".bash", ".zsh", ".bat", ".cmd",
    }
)  # fmt: skip
# Suffixes of the copies projects ship as a starting point for their own
# configuration: ``config.yml.example``, ``.env.dist``, ``env.sample``.
_TEMPLATE_SUFFIXES = frozenset({".example", ".sample", ".dist", ".template", ".tmpl"})
_BARE_VALUE_NAMES = frozenset({"Dockerfile", ".npmrc", ".pypirc", ".netrc"})

_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+")
# A credential word may carry a number (``password2``) and may be the end of
# a name written as one word (``pgpassword``, ``apitoken``, ``secretkey``).
_SECRET_NAME = re.compile(
    r"(?:^|_)(?:"
    r"[a-z]*(?:password|passwd|passphrase|secret|token|apikey|secretkey|accesskey|privatekey)"
    r"|pwd|pass|credentials?|(?:api|access|auth|private|signing|encryption)_key"
    r")\d*(?:_|$)"
)
# A word after the credential word that turns the name into metadata about
# a secret: ``token_url``, ``passwordField``, ``secret_name``, ``token_ttl_seconds``.
_METADATA_SUFFIXES = frozenset(
    {
        "file", "path", "dir", "url", "uri", "endpoint", "name", "id", "ref", "field",
        "header", "type", "length", "len", "size", "env", "var", "variable", "prefix",
        "suffix", "label", "prompt", "regex", "pattern", "format", "hash", "hashed",
        "digest", "expiry", "expires", "expiration", "ttl", "timeout", "policy",
        "strength", "min", "max", "count", "enabled", "required", "hint", "placeholder",
        "input", "param", "parameter", "column", "attribute", "option", "version",
        "algorithm", "scheme", "issuer", "audience", "scope", "scopes", "location", "message",
        "error", "class",
    }
)  # fmt: skip

# Words that mark a value as a stand-in when the name already says "secret".
_WEAK_VALUE_WORDS = (
    "password", "passwd", "secret", "token", "apikey", "api_key", "api-key",
    "test", "demo", "default", "undefined", "localhost",
)  # fmt: skip
# Spring and other JVM frameworks name key files as ``classpath:`` or
# ``file:`` resources.
_LOCATION_PREFIXES = ("/", "./", "../", "~/", "arn:", "classpath:", "classpath*:", "file:")
# Words joined by separators, optionally after a leading dot or colon:
# ``bearer_token_v``, ``iam:GetAccessKeyLastUsed``, ``.data-api``. A colon
# joins words only before a capital, as in a policy action name
# (``service:Action``): ``abc:defghi`` has the shape of ``user:password``.
_WORDS_ONLY = re.compile(r"[.:]?[A-Za-z]+(?:(?:[_.\- /]|:(?=[A-Z]))[A-Za-z]+)*")


# ``Basic <base64 of user:password>`` and ``Bearer <token>``, the two schemes
# of an HTTP Authorization header, wherever they appear on a line.
_AUTH_SCHEME = re.compile(
    r"(?<![A-Za-z])(?P<scheme>Basic|Bearer)\s+(?P<value>[A-Za-z0-9+/_.~-]{8,500}=*)(?![\w+/=.~-])",
    re.IGNORECASE,
)
# A parameter of a URL query string or a form body: ``?token=...&``.
_QUERY_PARAMETER = re.compile(
    r"[?&](?P<key>[A-Za-z_][A-Za-z0-9_.-]*)=(?P<value>[^&\s\"'`#<>()\[\]{},;\\]{8,200})"
    r"(?=[&\s\"'`#<>)\]},;\\]|$)"
)
_MIN_BEARER_LENGTH = 20
_MIN_BASIC_PASSWORD_LENGTH = 4


@dataclass(frozen=True)
class Assignment:
    """A credential-like name and the span of the literal assigned to it."""

    key: str
    start: int
    end: int


def allows_bare_values(path: str) -> bool:
    """True for config and shell files, where ``KEY=value`` needs no quotes.

    A template is judged by the name it is a template of, so
    ``config.yml.example`` is config and ``settings.py.example`` is code. One
    with nothing else in its name, such as ``env.example``, is config.
    """
    parsed = PurePosixPath(path)
    if parsed.name in _BARE_VALUE_NAMES or parsed.name.startswith(".env"):
        return True
    suffix = parsed.suffix.lower()
    if suffix in _TEMPLATE_SUFFIXES:
        inner = PurePosixPath(parsed.stem)
        return not inner.suffix or allows_bare_values(str(parsed.with_name(inner.name)))
    return suffix in _BARE_VALUE_EXTENSIONS


def find_assignments(content: str, *, bare_values: bool, quotes: str = "") -> list[Assignment]:
    """Return the hardcoded credentials assigned on one line.

    ``quotes`` are the characters that open a string in this file type. With
    them, a name that is itself text inside a string is not mistaken for an
    assignment: in ``log("password: ") + str("abc123def")`` the quote after
    ``password: `` closes the first string, it does not open a value.
    """
    pattern = _QUOTED_OR_BARE if bare_values else _QUOTED_ONLY
    found = []
    for match in pattern.finditer(content):
        group = next(
            name for name in ("quoted", "bare", "command") if match.group(name) is not None
        )
        if not (is_secret_name(match.group("key")) and _is_secret_value(match.group(group))):
            continue
        quote = match.group("quote")
        if quote and string_opener(content, match.start("quote"), quotes) == quote:
            continue
        found.append(Assignment(match.group("key"), *match.span(group)))
    return found


def find_named_secrets(path: str, content: str) -> list[Assignment]:
    """Every credential PF002 recognises on a line of the file at ``path``."""
    found = find_assignments(
        content, bare_values=allows_bare_values(path), quotes=string_quotes(path)
    )
    for extra in (*find_auth_headers(content), *find_query_parameters(content)):
        if all(extra.end <= item.start or extra.start >= item.end for item in found):
            found.append(extra)
    return found


def find_auth_headers(content: str) -> list[Assignment]:
    """Return the credentials written as an HTTP ``Basic`` or ``Bearer`` value.

    A Basic value must decode to ``user:password`` with a password that is
    not a placeholder, which rules out prose such as "Basic usage". A Bearer
    value must be long and mix letters and digits, which rules out
    "Bearer token" and ``Bearer <token>``.
    """
    found = []
    for match in _AUTH_SCHEME.finditer(content):
        value = match.group("value")
        if match.group("scheme").lower() == "basic":
            ok = _is_basic_credential(value)
        else:
            ok = _is_bearer_token(value)
        if ok:
            found.append(Assignment("Authorization", *match.span("value")))
    return found


def find_query_parameters(content: str) -> list[Assignment]:
    """Return the credentials passed as URL query or form parameters.

    ``https://api.example.com/v1?access_token=...`` and
    ``otpauth://totp/app?secret=...`` hold the credential in the link itself,
    in any file type.
    """
    return [
        Assignment(match.group("key"), *match.span("value"))
        for match in _QUERY_PARAMETER.finditer(content)
        if is_secret_name(match.group("key")) and _is_secret_value(match.group("value"))
    ]


def _is_basic_credential(value: str) -> bool:
    try:
        decoded = base64.b64decode(value + "=" * (-len(value) % 4), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return False
    user, colon, password = decoded.partition(":")
    if not (user and colon and decoded.isprintable()):
        return False
    return len(password) >= _MIN_BASIC_PASSWORD_LENGTH and not is_placeholder(password)


def _is_bearer_token(value: str) -> bool:
    if len(value) < _MIN_BEARER_LENGTH or is_placeholder(value):
        return False
    has_letter = any(char.isalpha() for char in value)
    return has_letter and any(char.isdigit() for char in value)


def is_secret_name(name: str) -> bool:
    """True if the name says it holds a credential rather than describes one.

    The name is split into words first, so ``apiKey``, ``API_KEY`` and
    ``api-key`` are treated alike and ``tokenizer`` is not mistaken for
    ``token``.
    """
    normalised = "_".join(word.lower() for word in _WORD.findall(name))
    match = _SECRET_NAME.search(normalised)
    if match is None:
        return False
    trailing = normalised[match.end() :].split("_")
    return not any(word in _METADATA_SUFFIXES for word in trailing)


def _is_secret_value(value: str) -> bool:
    if is_placeholder(value) or value.isdigit():
        return False
    lowered = value.lower()
    if any(word in lowered for word in _WEAK_VALUE_WORDS):
        return False
    if "://" in value or value.startswith(_LOCATION_PREFIXES):
        return False
    if _is_natural_language(value):
        return False
    # A value made only of words is an identifier or prose far more often
    # than a password, and nothing distinguishes the two.
    return _WORDS_ONLY.fullmatch(value) is None


def _is_natural_language(value: str) -> bool:
    """True for text in a language other than English, such as a translated label.

    Translation files map keys like ``currentPassword`` to the word for it
    in another language. Generated secrets use ASCII, so a letter outside it
    marks the value as text written for people.
    """
    return any(char.isalpha() and not char.isascii() for char in value)


class GenericSecretRule(LineRule):
    """Blocks literals assigned to names such as ``password`` or ``api_key``."""

    id = "PF002"
    name = "secret-assignment"
    description = "An added line hardcodes a credential in a named value or an auth header."
    default_severity = Severity.ERROR
    fix = "Load the value from the environment or a secret manager instead of hardcoding it."
    # Fixtures hold dummy credentials. Known provider formats are still
    # caught there by PF001.
    skips_test_files = True

    def applies_to(self, file: DiffFile) -> bool:
        # Lockfiles hold hashes, never credentials assigned to a name.
        return not is_lockfile(file.path)

    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        assignments = find_named_secrets(file.path, line.content)
        known = find_known_tokens(line.content)
        # A value that PF001 already names precisely is not reported twice.
        fresh = [
            assignment
            for assignment in assignments
            if all(
                assignment.end <= token.start or assignment.start >= token.end for token in known
            )
        ]
        if not fresh:
            return
        snippet = redact_line(file.path, line.content)
        for assignment in fresh:
            message = f"Hardcoded credential assigned to '{assignment.key}'"
            yield self.finding(file, message, line=line, snippet=snippet)
