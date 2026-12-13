"""Checks on the published CredData results.

The dataset is not in the repository, so the numbers cannot be reproduced
by a test. What can be checked is that the file is the generated document
and that nothing of the dataset leaked into it.
"""

from __future__ import annotations

import re

from benchmark.__main__ import CREDDATA_RESULTS_PATH
from benchmark.external import TOOL_NAMES
from benchmark.tools import PREFLIGHT_BLOCKING
from preflight.rules.secrets.tokens import find_known_tokens

TEXT = CREDDATA_RESULTS_PATH.read_text(encoding="utf-8")


def test_it_is_the_generated_document() -> None:
    assert TEXT.startswith("# Results on CredData\n")
    assert "https://github.com/Samsung/CredData" in TEXT
    assert re.search(r"Dataset revision: `[0-9a-f]{40}`, label fingerprint `[0-9a-f]{12}`", TEXT)
    for section in ("By file", "By line", "Without the largest repository", "By split"):
        assert f"\n## {section}\n" in TEXT


def test_every_tool_is_named_with_its_status() -> None:
    # The document lists the tools of the run it was generated from, which
    # may predate a tool added to the benchmark since.
    setup = TEXT.split("\n## Setup\n")[1].split("\n## ")[0]
    named = set(re.findall(r"^\| ([^|]+?) \| [^|]+ \| [^|]+ \| (?:ran|skipped)", setup, re.M))
    assert {PREFLIGHT_BLOCKING, "gitleaks", "detect-secrets"} <= named <= set(TOOL_NAMES)


def test_nothing_of_the_dataset_is_in_it() -> None:
    assert "data/" not in TEXT
    assert not re.search(r"\b[0-9a-f]{8}\.[a-z]+\b", TEXT), "looks like a dataset file name"
    for line in TEXT.splitlines():
        assert find_known_tokens(line) == []
