"""End-to-end secret checks on a realistic change full of look-alikes.

A dependency bump adds hundreds of random-looking strings to lockfiles. The
same change also leaks two real credentials. Only those two may be reported.
"""

from __future__ import annotations

import string
import uuid

from preflight.engine import run_rules
from preflight.findings import Finding
from preflight.models import DiffFile
from tests import tokens
from tests.helpers import added_file

BASE64 = string.ascii_letters + string.digits + "+/"
HEX = "0123456789abcdef"
SECRET_RULES = {"PF001", "PF002", "PF003"}


def _sri(seed: str) -> str:
    return "sha512-" + tokens.pseudo_random(86, BASE64, seed) + "=="


def _package_lock() -> DiffFile:
    lines = ["{", '  "packages": {']
    for index in range(40):
        lines += [
            f'    "node_modules/pkg-{index}": {{',
            f'      "version": "1.{index}.0",',
            f'      "resolved": "https://registry.npmjs.org/pkg-{index}/-/pkg-{index}-1.{index}.0.tgz",',
            f'      "integrity": "{_sri(str(index))}"',
            "    },",
        ]
    return added_file("package-lock.json", [*lines, "  }", "}"])


def _other_lockfiles() -> list[DiffFile]:
    go_sum, poetry = [], []
    for index in range(20):
        go_hash = tokens.pseudo_random(43, BASE64, f"go{index}")
        go_sum.append(f"github.com/org/mod{index} v1.{index}.0 h1:{go_hash}=")
        wheel_hash = tokens.pseudo_random(64, HEX, f"py{index}")
        poetry.append(f'    {{file = "pkg-{index}.whl", hash = "sha256:{wheel_hash}"}},')
    yarn = [f"  integrity {_sri(f'yarn{index}')}" for index in range(20)]
    return [
        added_file("go.sum", go_sum),
        added_file("poetry.lock", poetry),
        added_file("yarn.lock", yarn),
    ]


def _benign_source() -> DiffFile:
    return added_file(
        "src/build_info.py",
        [
            f'COMMIT = "{tokens.pseudo_random(40, HEX, "commit")}"',
            f'REQUEST_ID = "{uuid.UUID(int=0x1234567890ABCDEF1234567890ABCDEF)}"',
            f'BUNDLE_SHA256 = "{tokens.pseudo_random(64, HEX, "bundle")}"',
            f'SRI = "{_sri("source")}"',
            f'FAVICON = "data:image/png;base64,{tokens.pseudo_random(96, BASE64, "icon")}"',
            'AWS_DOCS_EXAMPLE = "AKIAIOSFODNN7EXAMPLE"',
            'API_KEY = os.environ["API_KEY"]',
            'PASSWORD_PLACEHOLDER = "<your-password>"',
        ],
    )


def _secret_findings(files: list[DiffFile]) -> list[Finding]:
    return [finding for finding in run_rules(files) if finding.rule_id in SECRET_RULES]


def test_lockfiles_and_benign_source_produce_no_secret_findings() -> None:
    files = [_package_lock(), *_other_lockfiles(), _benign_source()]
    assert _secret_findings(files) == []


def test_real_credentials_next_to_the_noise_are_the_only_findings() -> None:
    leaked = added_file(
        "config/production.env",
        [
            "LOG_LEVEL=info",
            f"STRIPE_SECRET_KEY={tokens.stripe_key()}",
            f"SESSION_SECRET={tokens.pseudo_random(48, seed='session')}",
            "DATABASE_URL=postgres://app:${DB_PASSWORD}@db/app",
        ],
    )
    files = [_package_lock(), leaked, *_other_lockfiles(), _benign_source()]
    assert [(f.path, f.line, f.rule_id) for f in _secret_findings(files)] == [
        ("config/production.env", 2, "PF001"),
        ("config/production.env", 3, "PF002"),
    ]


def test_provider_token_inside_a_lockfile_is_still_reported() -> None:
    url = f"https://oauth2:{tokens.gitlab_token()}@gitlab.com/group/private-pkg.git"
    lockfile = added_file("package-lock.json", [f'      "resolved": "{url}",'])
    assert [finding.rule_id for finding in _secret_findings([lockfile])] == ["PF001"]
