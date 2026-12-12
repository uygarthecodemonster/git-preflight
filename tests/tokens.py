"""Builds token-shaped strings at test time.

No file in this repository may contain a literal that looks like a real
credential: GitHub push protection would reject the push, and scanners would
flag the project itself. Every fake secret is therefore assembled here from a
prefix and a deterministic pseudo-random body.
"""

from __future__ import annotations

import base64
import hashlib
import json
import string

ALNUM = string.ascii_letters + string.digits
BASE32 = string.ascii_uppercase + "234567"


def pseudo_random(length: int, alphabet: str = ALNUM, seed: str = "0") -> str:
    """Characters derived from SHA-256: stable across runs and Python versions."""
    chars: list[str] = []
    counter = 0
    while len(chars) < length:
        digest = hashlib.sha256(f"{seed}:{counter}".encode()).digest()
        chars.extend(alphabet[byte % len(alphabet)] for byte in digest)
        counter += 1
    return "".join(chars[:length])


def aws_access_key_id(seed: str = "0", prefix: str = "AKIA") -> str:
    return prefix + pseudo_random(16, BASE32, seed)


def github_token(seed: str = "0", kind: str = "p") -> str:
    return f"gh{kind}_" + pseudo_random(36, ALNUM, seed)


def github_fine_grained_token(seed: str = "0") -> str:
    return (
        "github_pat_" + pseudo_random(22, ALNUM, seed) + "_" + pseudo_random(59, ALNUM, seed + "b")
    )


def stripe_key(seed: str = "0", kind: str = "sk", mode: str = "live") -> str:
    return f"{kind}_{mode}_" + pseudo_random(24, ALNUM, seed)


def stripe_webhook_secret(seed: str = "0") -> str:
    return "whsec_" + pseudo_random(32, ALNUM, seed)


def private_key_header(kind: str = "RSA") -> str:
    label = f"{kind} PRIVATE KEY" if kind else "PRIVATE KEY"
    return "-----BEGIN " + label + ("-----" if kind != "PGP" else " BLOCK-----")


def slack_token(seed: str = "0", kind: str = "b") -> str:
    digits = pseudo_random(24, string.digits, seed)
    return f"xox{kind}-{digits[:12]}-{digits[12:]}-" + pseudo_random(24, ALNUM, seed)


def slack_webhook_url(seed: str = "0") -> str:
    upper = string.ascii_uppercase + string.digits
    team, channel = pseudo_random(9, upper, seed), pseudo_random(9, upper, seed + "b")
    return f"https://hooks.slack.com/services/T{team}/B{channel}/" + pseudo_random(24, ALNUM, seed)


def gitlab_token(seed: str = "0") -> str:
    return "glpat-" + pseudo_random(20, ALNUM, seed)


def npm_token(seed: str = "0") -> str:
    return "npm_" + pseudo_random(36, ALNUM, seed)


def pypi_token(seed: str = "0") -> str:
    return "pypi-" + "AgEIcHlwaS5vcmc" + pseudo_random(70, ALNUM, seed)


def google_api_key(seed: str = "0") -> str:
    return "AIza" + pseudo_random(35, ALNUM, seed)


def sendgrid_key(seed: str = "0") -> str:
    return "SG." + pseudo_random(22, ALNUM, seed) + "." + pseudo_random(43, ALNUM, seed + "b")


def twilio_key(seed: str = "0") -> str:
    return "SK" + pseudo_random(32, "0123456789abcdef", seed)


def openai_key(seed: str = "0", prefix: str = "sk-proj-") -> str:
    # The two halves around the marker are 20 characters long in the original
    # "sk-" keys and 74 in project and service account keys. Other scanners
    # match those lengths exactly, so a key of another shape would be a case
    # that only this project's looser pattern can find.
    half = 20 if prefix == "sk-" else 74
    return (
        prefix
        + pseudo_random(half, ALNUM, seed)
        + "T3BlbkFJ"
        + pseudo_random(half, ALNUM, seed + "b")
    )


def anthropic_key(seed: str = "0") -> str:
    # Real keys carry 95 characters after the prefix and end in "AA".
    return "sk-ant-" + "api03-" + pseudo_random(93, ALNUM, seed) + "AA"


def hugging_face_token(seed: str = "0") -> str:
    return "hf_" + pseudo_random(34, string.ascii_letters, seed)


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def json_web_token(seed: str = "0") -> str:
    header = _base64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = _base64url(json.dumps({"sub": f"user-{seed}", "admin": True}).encode())
    return f"{header}.{payload}." + pseudo_random(43, ALNUM + "-_", seed)
