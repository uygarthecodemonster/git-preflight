"""PF011: personal data in added lines.

Email addresses, phone numbers and bank account numbers of real people do
not belong in a repository: once pushed, they are copied to every clone
and kept in history. The rule warns and never blocks by default, because
whether a contact address belongs in a file is a judgement only the author
can make. Values made for documentation are skipped.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from functools import cache

from preflight.findings import Finding, Severity
from preflight.models import DiffFile, DiffLine
from preflight.rules.base import LineRule
from preflight.rules.lexing import in_string, string_quotes
from preflight.rules.secrets.values import is_placeholder
from preflight.rules.sensitive import redact_line

_EMAIL = re.compile(
    r"(?<![\w.%+-])(?P<local>[A-Za-z0-9][A-Za-z0-9._%+-]{0,63})@"
    r"(?P<domain>(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+(?P<tld>[A-Za-z]{2,24}))"
    r"(?![\w-]|\.[A-Za-z0-9])"
)
# Domains reserved for documentation and testing (RFC 2606, RFC 6761), and
# the endings of addresses that are not anyone's mailbox.
_RESERVED_DOMAINS = ("example.com", "example.org", "example.net")
_RESERVED_ENDINGS = (".example", ".test", ".invalid", ".localhost", ".local", ".internal")
_NOT_A_PERSON = re.compile(
    r"^(?:no-?reply|do-?not-?reply|mailer-daemon|postmaster|bounces?|git)(?:[+.-]|$)",
    re.IGNORECASE,
)
_PLACEHOLDER_LOCAL_PARTS = frozenset(
    {
        "user", "username", "name", "email", "mail", "you", "your", "yourname", "me",
        "someone", "somebody", "person", "foo", "bar", "test", "john.doe", "jane.doe",
        "first.last", "firstname.lastname",
    }
)  # fmt: skip
# In Python, ``@`` outside a string or comment multiplies matrices: ``x@self.weight``.
_MATMUL_SUFFIXES = (".py", ".pyi")
# ``logo@2x.png`` is an image, ``app@1.2.3.js`` a bundle.
_FILE_EXTENSIONS = frozenset(
    {
        "png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "bmp", "avif", "js", "mjs",
        "cjs", "ts", "tsx", "jsx", "css", "scss", "map", "json", "md", "txt", "html",
        "py", "rb", "go", "rs", "java", "kt", "swift", "php", "lock", "toml", "yaml", "yml",
    }
)  # fmt: skip

# ``+`` and a country code, then groups of digits separated by a space, a
# dot, a dash or brackets: ``+31 6 1234 5678``, ``+1 (415) 555-0142``.
# Every group after the first starts with a separator, so a run of digits
# can be split only one way and a failed match cannot backtrack through it.
_PHONE = re.compile(r"(?<![\w+.])\+[1-9]\d*(?:(?:[ .-]\(?|\(|\)[ .-]?)\d+)*")
# A number that runs on into an identifier or a decimal is not a phone number.
_RUNS_ON = re.compile(r"[\w.]*\d")
_MIN_PHONE_DIGITS = 8
_MAX_PHONE_DIGITS = 15  # the longest number E.164 allows
# In North America, 555-0100 to 555-0199 after any area code are fictional.
_FICTIONAL_PHONE = re.compile(r"^1\d{3}55501\d{2}$")

# Two letters and two check digits, then as many characters as the
# country's IBANs have, in groups of four or written together:
# ``NL91 ABNA 0417 1643 00``. Taking exactly that many leaves a word that
# follows, such as ``BIC`` or ``EUR``, out of the match.
_IBAN_START = re.compile(r"(?<![A-Za-z0-9])(?P<country>[A-Z]{2})\d{2}")
# Lengths from the IBAN registry, by country code.
_IBAN_LENGTHS = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22,
    "BH": 22, "BR": 29, "BY": 28, "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22,
    "DK": 18, "DO": 28, "EE": 20, "EG": 29, "ES": 24, "FI": 18, "FO": 18, "FR": 27,
    "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28, "HR": 21, "HU": 28,
    "IE": 22, "IL": 23, "IQ": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20,
    "LB": 28, "LC": 32, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MD": 24,
    "ME": 22, "MK": 19, "MR": 27, "MT": 31, "MU": 30, "NL": 18, "NO": 15, "PK": 24,
    "PL": 28, "PS": 29, "PT": 25, "QA": 29, "RO": 24, "RS": 22, "SA": 24, "SC": 31,
    "SE": 24, "SI": 19, "SK": 24, "SM": 27, "ST": 25, "SV": 28, "TL": 23, "TN": 24,
    "TR": 26, "UA": 29, "VA": 22, "VG": 24, "XK": 20,
}  # fmt: skip
# Example numbers printed in the IBAN standard and in bank documentation.
_EXAMPLE_IBANS = frozenset(
    {"GB82WEST12345698765432", "DE89370400440532013000", "NL91ABNA0417164300",
     "FR1420041010050500013M02606", "BE68539007547034", "CH9300762011623852957"}
)  # fmt: skip


def find_emails(content: str, path: str = "") -> list[tuple[int, int]]:
    """Spans of the email addresses on a line that may belong to a person.

    ``path`` is the file the line is in, when known: in Python code an
    ``@`` outside strings and comments is an operator.
    """
    in_python = path.lower().endswith(_MATMUL_SUFFIXES)
    spans = []
    for match in _EMAIL.finditer(content):
        local, domain = match.group("local"), match.group("domain").lower()
        if match.group("tld").lower() in _FILE_EXTENSIONS:
            continue
        if domain.endswith(_RESERVED_ENDINGS) or any(
            domain == reserved or domain.endswith("." + reserved) for reserved in _RESERVED_DOMAINS
        ):
            continue
        if domain.startswith("example.") or "noreply" in domain:
            continue
        if _NOT_A_PERSON.match(local) or local.lower() in _PLACEHOLDER_LOCAL_PARTS:
            continue
        if content[match.end() : match.end() + 1] == ":":
            continue  # an ssh remote: git@host:owner/repo
        if _in_url_authority(content, match.start()):
            continue  # the user, or user:password, of a URL, which PF001 judges
        if in_python and not _in_python_text(content, match.start(), path):
            continue
        spans.append(match.span())
    return spans


def _in_url_authority(content: str, position: int) -> bool:
    """True if ``position`` follows ``scheme://`` with no path or space in between."""
    scheme_end = content.rfind("://", 0, position)
    if scheme_end == -1:
        return False
    between = content[scheme_end + 3 : position]
    return not any(char.isspace() or char in "/@" for char in between)


def _in_python_text(content: str, position: int, path: str) -> bool:
    """True if ``position`` is inside a string literal or a comment of a Python line."""
    quotes = string_quotes(path)
    if in_string(content, position, quotes):
        return True
    hash_index = content.find("#")
    while hash_index != -1 and hash_index < position:
        if not in_string(content, hash_index, quotes):
            return True
        hash_index = content.find("#", hash_index + 1)
    return False


def find_phone_numbers(content: str) -> list[tuple[int, int]]:
    """Spans of the international phone numbers on a line."""
    spans = []
    for match in _PHONE.finditer(content):
        digits = re.sub(r"\D", "", match.group())
        if not _MIN_PHONE_DIGITS <= len(digits) <= _MAX_PHONE_DIGITS:
            continue
        if _RUNS_ON.match(content, match.end()):
            continue
        if is_placeholder(digits) or _FICTIONAL_PHONE.match(digits):
            continue
        spans.append(match.span())
    return spans


@cache
def _account_number(length: int) -> re.Pattern[str]:
    """The part of an IBAN of ``length`` characters after the check digits."""
    groups, rest = divmod(length - 4, 4)
    tail = f"(?: ?[A-Z0-9]{{{rest}}})" if rest else ""
    return re.compile(f"(?: ?[A-Z0-9]{{4}}){{{groups}}}{tail}(?![A-Za-z0-9])")


def is_valid_iban(text: str) -> bool:
    """True if ``text`` is an IBAN with the right length and check digits."""
    iban = text.replace(" ", "")
    if _IBAN_LENGTHS.get(iban[:2]) != len(iban):
        return False
    rearranged = iban[4:] + iban[:4]
    return int("".join(str(int(char, 36)) for char in rearranged)) % 97 == 1


def find_ibans(content: str) -> list[tuple[int, int]]:
    """Spans of the valid IBANs on a line, leaving out published examples."""
    spans: list[tuple[int, int]] = []
    for start in _IBAN_START.finditer(content):
        length = _IBAN_LENGTHS.get(start.group("country"))
        if length is None or (spans and start.start() < spans[-1][1]):
            continue
        rest = _account_number(length).match(content, start.end())
        if rest is None:
            continue
        iban = content[start.start() : rest.end()]
        if is_valid_iban(iban) and iban.replace(" ", "") not in _EXAMPLE_IBANS:
            spans.append((start.start(), rest.end()))
    return spans


_KINDS = (
    ("email address", "email addresses"),
    ("international phone number", "international phone numbers"),
    ("IBAN", "IBANs"),
)


class PersonalDataRule(LineRule):
    """Warns about email addresses, phone numbers and IBANs of real people."""

    id = "PF011"
    name = "personal-data"
    description = "An added line contains an email address, a phone number or an IBAN."
    default_severity = Severity.WARNING
    fix = "Use a documentation value such as user@example.com, or keep the data out of the repo."

    def check_line(self, file: DiffFile, line: DiffLine) -> Iterator[Finding]:
        content = line.content
        every_kind = (
            find_emails(content, file.path),
            find_phone_numbers(content),
            find_ibans(content),
        )
        found = [
            (one if len(spans) == 1 else many, spans)
            for (one, many), spans in zip(_KINDS, every_kind, strict=True)
            if spans
        ]
        if not found:
            return
        snippet = redact_line(file.path, content)
        for kind, _ in found:
            yield self.finding(file, f"Possible personal data: {kind}", line=line, snippet=snippet)
