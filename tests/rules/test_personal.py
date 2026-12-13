"""Tests for PF011, the personal data rule.

Addresses, numbers and IBANs are put together at test time, so that this
file holds no complete one and its own check stays quiet.
"""

from __future__ import annotations

import time

import pytest

from benchmark.tools import SECRET_RULES, parse_preflight
from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.rules import RuleContext, rule_ids
from preflight.rules.personal import (
    PersonalDataRule,
    find_emails,
    find_ibans,
    find_phone_numbers,
    is_valid_iban,
)
from tests.helpers import added_file, modified_file

AT = "@"


def _email(local: str, domain: str) -> str:
    return local + AT + domain


def _iban(country: str, account: str) -> str:
    """An IBAN for ``account`` with check digits that make it valid."""
    rearranged = account + country + "00"
    remainder = int("".join(str(int(char, 36)) for char in rearranged)) % 97
    return f"{country}{98 - remainder:02d}{account}"


def _phone(*groups: str, separator: str = " ") -> str:
    return "+" + separator.join(groups)


ADA = _email("ada.lovelace", "analytical-engines.co.uk")
DUTCH_IBAN = _iban("NL", "RABO0300065264")
GERMAN_IBAN = _iban("DE", "50010517" + "0648489890")
DUTCH_MOBILE = _phone("31", "6", "4829", "1736")


def _run(file: DiffFile) -> list[Finding]:
    return list(PersonalDataRule().check_file(file, RuleContext(files=(file,))))


def _spans(find: object, text: str, *path: str) -> list[str]:
    assert callable(find)
    return [text[start:end] for start, end in find(text, *path)]


class TestEmails:
    @pytest.mark.parametrize(
        "line",
        [
            f"maintainer = {ADA}",
            f'"contact": "{_email("j.smith", "acme-industries.nl")}",',
            f"Send questions to <{_email('support', 'mycompany.io')}>.",
            f"mailto:{_email('noor', 'uni.example-university.edu')}",
            f"Signed-off-by: Ada <{ADA}>",
        ],
    )
    def test_found(self, line: str) -> None:
        assert len(find_emails(line)) == 1

    @pytest.mark.parametrize(
        "line",
        [
            f"email = {_email('ada', 'example.com')}",
            f"email = {_email('ada', 'mail.example.org')}",
            f"email = {_email('ada', 'example.de')}",
            f"email = {_email('ada', 'shop.test')}",
            f"email = {_email('ada', 'corp.invalid')}",
            f"email = {_email('ada', 'printer.local')}",
            f"from = {_email('noreply', 'acme-industries.nl')}",
            f"from = {_email('no-reply', 'acme-industries.nl')}",
            f"from = {_email('do-not-reply', 'acme-industries.nl')}",
            f"author = {_email('123+ada', 'users.noreply.github.com')}",
            f"placeholder: {_email('you', 'yourcompany.com')}",
            f"placeholder: {_email('john.doe', 'acme-industries.nl')}",
            "git remote add origin " + _email("git", "github.com") + ":owner/repo.git",
            "url = ssh://" + _email("deploy", "build-host.acme-industries.nl") + "/srv/repo",
            '<img src="logo' + AT + '2x.png">',
            'import "lodash' + AT + '4.17.21/index.js"',
            "npm install " + AT + "types/node",
            "@decorator",
            "user" + AT + "localhost",
        ],
    )
    def test_not_found(self, line: str) -> None:
        assert find_emails(line) == []


class TestPhoneNumbers:
    @pytest.mark.parametrize(
        "number",
        [
            DUTCH_MOBILE,
            _phone("31", "20", "794", "6283"),
            _phone("31", "20", "794", "6283", separator="-"),
            _phone("44", "20", "7946", "0958"),
            _phone("1", "(415)", "839-2671"),
            _phone("49152", "04837261", separator=""),
        ],
    )
    def test_found(self, number: str) -> None:
        line = f"phone: {number}"
        assert _spans(find_phone_numbers, line) == [number]

    @pytest.mark.parametrize(
        "line",
        [
            "phone: +31 6 12345678",
            "phone: +31 6 00000000",
            "phone: +1 415 555 0142",
            "offset: +01:00",
            "version: 1.2.3+20240101",
            "x = a +12",
            "total = n+31612345",
            "phone: +31 6",
            "id: +1234567890123456789",
            "phone: 06 4829 1736",
        ],
    )
    def test_not_found(self, line: str) -> None:
        assert find_phone_numbers(line) == []


class TestIbans:
    def test_valid_ibans_are_found(self) -> None:
        line = f"Pay to {DUTCH_IBAN} or {GERMAN_IBAN}."
        assert _spans(find_ibans, line) == [DUTCH_IBAN, GERMAN_IBAN]

    def test_groups_of_four_are_found(self) -> None:
        grouped = " ".join(GERMAN_IBAN[index : index + 4] for index in range(0, 22, 4))
        assert _spans(find_ibans, f"IBAN: {grouped}") == [grouped]

    def test_check_digits_are_verified(self) -> None:
        wrong = DUTCH_IBAN[:2] + f"{(int(DUTCH_IBAN[2:4]) + 1) % 100:02d}" + DUTCH_IBAN[4:]
        assert is_valid_iban(DUTCH_IBAN)
        assert not is_valid_iban(wrong)
        assert find_ibans(f"iban = {wrong}") == []

    def test_the_length_must_fit_the_country(self) -> None:
        assert not is_valid_iban(_iban("NL", "RABO03000652641"))
        assert not is_valid_iban(_iban("QQ", "RABO0300065264"))

    def test_published_examples_are_skipped(self) -> None:
        assert find_ibans("IBAN: " + "GB82 WEST " + "1234 5698 7654 32") == []

    def test_other_upper_case_codes_are_not_ibans(self) -> None:
        assert find_ibans("SHA256 ABCD1234EFGH5678IJKL") == []


class TestRule:
    def test_a_finding_names_the_kind_and_redacts_the_value(self) -> None:
        (finding,) = _run(added_file("docs/team.md", [f"Ada: {ADA}"]))
        assert finding.rule_id == "PF011"
        assert finding.severity is Severity.WARNING
        assert finding.message == "Possible personal data: email address"
        assert ADA not in str(finding)
        assert finding.snippet == "Ada: ada.****"

    def test_each_kind_on_a_line_is_reported_once(self) -> None:
        other = _email("grace", "hopper-labs.org")
        line = f"{ADA}, {other}, {DUTCH_MOBILE}, {DUTCH_IBAN}"
        findings = _run(added_file("contacts.csv", [line]))
        assert [finding.message for finding in findings] == [
            "Possible personal data: email addresses",
            "Possible personal data: international phone number",
            "Possible personal data: IBAN",
        ]
        for value in (ADA, other, DUTCH_MOBILE, DUTCH_IBAN):
            assert all(value not in str(finding) for finding in findings)

    def test_only_added_lines_are_checked(self) -> None:
        file = modified_file("contacts.csv", removed=[f"old: {ADA}"], added=["new: none"])
        assert _run(file) == []

    def test_test_files_are_checked(self) -> None:
        assert len(_run(added_file("tests/fixtures/users.json", [f'"email": "{ADA}"']))) == 1

    def test_the_rule_is_registered(self) -> None:
        assert "PF011" in rule_ids()


def test_personal_data_is_kept_out_of_the_secret_benchmarks() -> None:
    assert "PF011" not in SECRET_RULES
    report = (
        '{"findings": [{"rule_id": "PF011", "severity": "warning", "path": "a.md", '
        '"line": 1, "blocking": false}]}'
    )
    assert parse_preflight(report, blocking_only=False) == []


class TestNotAddresses:
    @pytest.mark.parametrize(
        "line",
        [
            "w = 'https://deploy:" + "Xk9pLm2Q" + AT + "git.acme-industries.nl/repo.git'",
            "REDIS_URL=redis://default:" + "Xk9pLm2Qr" + AT + "cache.acme-industries.io",
            "git clone https://x-access-token:" + "abc123" + AT + "github.com/o/r.git",
        ],
    )
    def test_the_user_of_a_url_is_not_an_address(self, line: str) -> None:
        assert find_emails(line) == []

    def test_an_address_after_a_url_is_found(self) -> None:
        line = f"see https://acme-industries.nl/team or write to {ADA}"
        assert _spans(find_emails, line) == [ADA]

    @pytest.mark.parametrize(
        "line",
        [
            "scores = (q" + AT + "k.transpose(-2, -1)) * scale",
            "y = x" + AT + "self.weight",
            "out = inputs" + AT + "self.kernel + bias",
        ],
    )
    def test_a_matrix_product_in_python_is_not_an_address(self, line: str) -> None:
        assert find_emails(line, "model.py") == []
        assert find_emails(line, "notes.md") != []

    @pytest.mark.parametrize("line", [f'AUTHOR = "{ADA}"', f"x = 1  # ask {ADA}", f"'''{ADA}'''"])
    def test_an_address_in_a_python_string_or_comment_is_found(self, line: str) -> None:
        assert _spans(find_emails, line, "setup.py") == [ADA]


class TestWhatFollows:
    @pytest.mark.parametrize(
        ("before", "after"),
        [("IBAN: ", " BIC: BKAUATWW"), ("IBAN ", " EUR"), ("", " PLN"), ("pay to ", ".")],
    )
    def test_an_iban_followed_by_a_word_is_found(self, before: str, after: str) -> None:
        austrian = _iban("AT", "1904300234573201")
        grouped = " ".join(austrian[i : i + 4] for i in range(0, len(austrian), 4))
        for iban in (austrian, grouped):
            assert _spans(find_ibans, before + iban + after) == [iban]

    def test_an_iban_running_into_a_word_is_not_found(self) -> None:
        assert find_ibans(_iban("AT", "1904300234573201") + "EUR") == []

    def test_a_number_running_on_into_a_word_is_not_a_phone_number(self) -> None:
        assert find_phone_numbers(DUTCH_MOBILE + "abc1") == []
        assert find_phone_numbers(DUTCH_MOBILE + "_v2") == []

    @pytest.mark.parametrize(
        "line",
        [
            "+1" + "2" * 40 + "a" * 50_000,
            "+" + "2" * 50_000,
            (" +" + "2" * 200) * 250,
            (" +" + "2" * 34) * 1_500,
            ("AT61 " + "1904 " * 4) * 2_000,
        ],
    )
    def test_long_lines_take_linear_time(self, line: str) -> None:
        started = time.perf_counter()
        find_phone_numbers(line)
        find_ibans(line)
        assert time.perf_counter() - started < 1.0
