"""Turns case templates into file content.

No file in this repository may hold a string shaped like a real credential:
GitHub push protection rejects such a push. The dataset therefore stores
templates such as ``%%github_token%%`` and the values are built here, when
the dataset is loaded, from a prefix and a deterministic pseudo-random body.

The provider formats come from ``tests/tokens.py``, the same builders the
unit tests use, so there is one description of each format in the project.
"""

from __future__ import annotations

import re
import string
from collections.abc import Callable

from tests import tokens

BASE64 = tokens.ALNUM + "+/"
HEX = "0123456789abcdef"
PASSWORD = tokens.ALNUM + "!#%&*+-=?@^_"
_PEM_LINE = 64
_PLACEHOLDER = re.compile(r"%%(?P<name>[a-z0-9_]+)(?:\((?P<args>[^)%]*)\))?%%")

Generator = Callable[..., str]


class TemplateError(ValueError):
    """A template names an unknown generator or passes it bad arguments."""


def _random(seed: str, length: str = "32") -> str:
    return tokens.pseudo_random(int(length), tokens.ALNUM, seed)


def _base64(seed: str, length: str = "64") -> str:
    return tokens.pseudo_random(int(length), BASE64, seed)


def _hex(seed: str, length: str = "40") -> str:
    return tokens.pseudo_random(int(length), HEX, seed)


def _digits(seed: str, length: str = "12") -> str:
    return tokens.pseudo_random(int(length), string.digits, seed)


def _upper(seed: str, length: str = "10") -> str:
    return tokens.pseudo_random(int(length), string.ascii_uppercase + string.digits, seed)


def _password(seed: str, length: str = "16") -> str:
    """A generated password: mixed case, digits and punctuation."""
    body = tokens.pseudo_random(int(length) - 4, PASSWORD, seed)
    # Guarantee every character class, as password generators do.
    upper = tokens.pseudo_random(1, string.ascii_uppercase, seed)
    lower = tokens.pseudo_random(1, string.ascii_lowercase, seed)
    return body + upper + lower + "7#"


def _uuid(seed: str) -> str:
    raw = tokens.pseudo_random(32, HEX, seed)
    return f"{raw[:8]}-{raw[8:12]}-4{raw[13:16]}-a{raw[17:20]}-{raw[20:]}"


def _repeat(seed: str, char: str, count: str) -> str:
    return char * int(count)


def _pem_body(seed: str, lines: str = "6") -> str:
    """Base64 lines as they appear between PEM markers."""
    text = tokens.pseudo_random(int(lines) * _PEM_LINE, BASE64, seed)
    return "\n".join(text[i : i + _PEM_LINE] for i in range(0, len(text), _PEM_LINE))


def _private_key(seed: str, kind: str = "RSA", lines: str = "6") -> str:
    header = tokens.private_key_header(kind)
    footer = header.replace("BEGIN", "END")
    return f"{header}\n{_pem_body(seed, lines)}\n{footer}"


def _aws_secret_access_key(seed: str) -> str:
    return tokens.pseudo_random(40, BASE64, seed)


def _aws_example_key(seed: str) -> str:
    """The access key ID that the AWS documentation uses in its examples."""
    return "AKIA" + "IOSFODNN7" + "EXAMPLE"


def _aws_example_secret(seed: str) -> str:
    """The secret access key that the AWS documentation uses in its examples."""
    return "wJalrXUtnFEMI" + "/K7MDENG/" + "bPxRfiCY" + "EXAMPLEKEY"


def _stripe_key(seed: str, kind: str = "sk", mode: str = "live") -> str:
    return tokens.stripe_key(seed, kind, mode)


def _github_token(seed: str, kind: str = "p") -> str:
    return tokens.github_token(seed, kind)


def _slack_token(seed: str, kind: str = "b") -> str:
    return tokens.slack_token(seed, kind)


GENERATORS: dict[str, Generator] = {
    # Provider credential formats.
    "aws_access_key_id": tokens.aws_access_key_id,
    "aws_secret_access_key": _aws_secret_access_key,
    "github_token": _github_token,
    "github_fine_grained_token": tokens.github_fine_grained_token,
    "stripe_key": _stripe_key,
    "stripe_webhook_secret": tokens.stripe_webhook_secret,
    "slack_token": _slack_token,
    "slack_webhook_url": tokens.slack_webhook_url,
    "gitlab_token": tokens.gitlab_token,
    "npm_token": tokens.npm_token,
    "pypi_token": tokens.pypi_token,
    "google_api_key": tokens.google_api_key,
    "sendgrid_key": tokens.sendgrid_key,
    "twilio_key": tokens.twilio_key,
    "openai_key": tokens.openai_key,
    "anthropic_key": tokens.anthropic_key,
    "hugging_face_token": tokens.hugging_face_token,
    "json_web_token": tokens.json_web_token,
    "private_key": _private_key,
    # Documented example values, safe by design.
    "aws_example_key": _aws_example_key,
    "aws_example_secret": _aws_example_secret,
    # Raw material for everything else.
    "random": _random,
    "base64": _base64,
    "hex": _hex,
    "digits": _digits,
    "upper": _upper,
    "password": _password,
    "uuid": _uuid,
    "repeat": _repeat,
    "pem_body": _pem_body,
}


def render(template: str, seed: str) -> str:
    """Replace every ``%%name%%`` or ``%%name(args)%%`` in ``template``.

    ``seed`` makes the output reproducible. Each placeholder also mixes in
    its position, so two placeholders of the same kind in one template give
    different values.
    """
    position = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal position
        position += 1
        name = match.group("name")
        generator = GENERATORS.get(name)
        if generator is None:
            raise TemplateError(f"unknown generator {name!r}")
        raw = match.group("args")
        args = [arg.strip() for arg in raw.split(",")] if raw else []
        try:
            return generator(f"{seed}:{position}", *args)
        except (TypeError, ValueError) as error:
            raise TemplateError(f"bad arguments for {name!r}: {raw!r}") from error

    return _PLACEHOLDER.sub(replace, template)
