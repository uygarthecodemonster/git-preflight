"""Tests for PF001, the known token format rule."""

from __future__ import annotations

import pytest

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.rules import RuleContext
from preflight.rules.secrets import KnownTokenRule
from tests import tokens
from tests.helpers import added_file, binary_file, modified_file


def _run(file: DiffFile) -> list[Finding]:
    return list(KnownTokenRule().check_file(file, RuleContext(files=(file,))))


def _messages(path: str, line: str) -> list[str]:
    return [finding.message for finding in _run(added_file(path, [line]))]


class TestRule:
    def test_finding_shape_and_redaction(self) -> None:
        key = tokens.aws_access_key_id()
        (finding,) = _run(added_file("config.py", ["x = 1", f'AWS_KEY = "{key}"']))
        assert finding.rule_id == "PF001"
        assert finding.severity is Severity.ERROR
        assert finding.line == 2
        assert finding.message == "AWS access key ID detected"
        assert finding.snippet == 'AWS_KEY = "AKIA****"'
        assert key not in str(finding)

    def test_every_token_on_a_line_is_reported_and_redacted(self) -> None:
        first, second = tokens.aws_access_key_id("a"), tokens.aws_access_key_id("b")
        findings = _run(added_file("config.py", [f"keys = ['{first}', '{second}']"]))
        assert len(findings) == 2
        assert {finding.snippet for finding in findings} == {"keys = ['AKIA****', 'AKIA****']"}

    def test_only_added_lines_are_checked(self) -> None:
        key = tokens.aws_access_key_id()
        file = modified_file("config.py", context=[f"old = '{key}'"], removed=[f"gone = '{key}'"])
        assert _run(file) == []

    def test_binary_files_are_skipped(self) -> None:
        assert _run(binary_file("config.py")) == []


class TestAwsAccessKeyId:
    @pytest.mark.parametrize("prefix", ["AKIA", "ASIA", "ABIA", "ACCA"])
    def test_key_types(self, prefix: str) -> None:
        key = tokens.aws_access_key_id(prefix=prefix)
        assert _messages(".env", f"AWS_ACCESS_KEY_ID={key}") == ["AWS access key ID detected"]

    @pytest.mark.parametrize(
        "template",
        ['key = "{}"', "aws_access_key_id: {}", "export AWS_ACCESS_KEY_ID={}", "<key>{}</key>"],
    )
    def test_surrounding_syntax(self, template: str) -> None:
        line = template.format(tokens.aws_access_key_id())
        assert _messages("settings.txt", line) == ["AWS access key ID detected"]

    def test_wrong_length_is_not_a_key(self) -> None:
        key = tokens.aws_access_key_id()
        assert _messages(".env", f"ID={key[:-1]}") == []
        assert _messages(".env", f"ID={key}A") == []

    def test_key_inside_a_longer_word_is_not_a_key(self) -> None:
        key = tokens.aws_access_key_id()
        assert _messages(".env", f"ID=X{key}") == []
        assert _messages(".env", f"ID={key}_SUFFIX") == []

    def test_lower_case_is_not_a_key(self) -> None:
        assert _messages(".env", f"ID={tokens.aws_access_key_id().lower()}") == []


class TestGitHubTokens:
    @pytest.mark.parametrize("kind", ["p", "o", "u", "s", "r"])
    def test_token_kinds(self, kind: str) -> None:
        token = tokens.github_token(kind=kind)
        assert _messages("ci.sh", f"export GH_TOKEN={token}") == ["GitHub token detected"]

    def test_fine_grained_token(self) -> None:
        line = f'TOKEN = "{tokens.github_fine_grained_token()}"'
        assert _messages("deploy.py", line) == ["GitHub fine-grained token detected"]

    def test_token_in_a_remote_url(self) -> None:
        line = f"git clone https://x-access-token:{tokens.github_token()}@github.com/o/r.git"
        (finding,) = _run(added_file("ci.sh", [line]))
        assert finding.snippet == "git clone https://x-access-token:ghp_****@github.com/o/r.git"

    def test_short_or_unknown_prefix_is_not_a_token(self) -> None:
        token = tokens.github_token()
        assert _messages("ci.sh", f"T={token[:30]}") == []
        assert _messages("ci.sh", f"T=ghx_{token[4:]}") == []
        assert _messages("ci.sh", f"T=xghp_{token[4:]}") == []


class TestStripeKeys:
    @pytest.mark.parametrize(
        ("kind", "mode"),
        [("sk", "live"), ("sk", "test"), ("rk", "live"), ("rk", "test")],
    )
    def test_secret_and_restricted_keys(self, kind: str, mode: str) -> None:
        key = tokens.stripe_key(kind=kind, mode=mode)
        (finding,) = _run(added_file("billing.js", [f"const stripe = Stripe('{key}');"]))
        assert finding.message == "Stripe API key detected"
        assert finding.snippet == f"const stripe = Stripe('{kind}_{mode[0]}****');"

    def test_webhook_secret(self) -> None:
        line = f"STRIPE_WEBHOOK_SECRET={tokens.stripe_webhook_secret()}"
        assert _messages(".env", line) == ["Stripe webhook secret detected"]

    def test_publishable_key_is_not_a_secret(self) -> None:
        publishable = "pk" + tokens.stripe_key()[2:]
        assert _messages("billing.js", f"const key = '{publishable}';") == []

    def test_short_key_is_not_a_secret(self) -> None:
        assert _messages("billing.js", f"const key = '{tokens.stripe_key()[:20]}';") == []


class TestPrivateKeys:
    @pytest.mark.parametrize("kind", ["RSA", "EC", "DSA", "OPENSSH", "ENCRYPTED", "PGP", ""])
    def test_key_types(self, kind: str) -> None:
        header = tokens.private_key_header(kind)
        (finding,) = _run(added_file("deploy/id_key.pem", [header, "MIIEvQIBADANBg"]))
        assert finding.message == "Private key detected"
        assert finding.line == 1

    def test_header_is_shown_without_redaction(self) -> None:
        header = tokens.private_key_header("OPENSSH")
        (finding,) = _run(added_file("id_ed25519", [header]))
        assert finding.snippet == header

    def test_key_embedded_in_a_string(self) -> None:
        line = f'KEY = "{tokens.private_key_header()}\\nMIIEvQIBADANBg..."'
        assert _messages("settings.py", line) == ["Private key detected"]

    @pytest.mark.parametrize(
        "line",
        [
            "-----BEGIN PUBLIC KEY-----",
            "-----BEGIN CERTIFICATE-----",
            "-----BEGIN RSA PUBLIC KEY-----",
            "-----END RSA PRIVATE KEY-----",
            "BEGIN PRIVATE KEY",
        ],
    )
    def test_public_material_and_footers_are_not_private_keys(self, line: str) -> None:
        assert _messages("certs/server.pem", line) == []


class TestSlack:
    @pytest.mark.parametrize("kind", ["b", "p", "a", "r", "s"])
    def test_token_kinds(self, kind: str) -> None:
        line = f'slack = WebClient(token="{tokens.slack_token(kind=kind)}")'
        assert _messages("notify.py", line) == ["Slack token detected"]

    def test_webhook_url(self) -> None:
        (finding,) = _run(added_file("alert.sh", [f"curl -X POST {tokens.slack_webhook_url()}"]))
        assert finding.message == "Slack webhook URL detected"
        assert finding.snippet == "curl -X POST http****"

    def test_documentation_urls_are_not_webhooks(self) -> None:
        assert _messages("README.md", "See https://hooks.slack.com/services/ for details.") == []
        assert _messages("README.md", "Tokens start with xoxb- followed by digits.") == []


class TestPackageAndForgeTokens:
    def test_gitlab_token(self) -> None:
        line = f"GITLAB_TOKEN: {tokens.gitlab_token()}"
        assert _messages(".gitlab-ci.yml", line) == ["GitLab token detected"]

    def test_npm_token(self) -> None:
        line = f"//registry.npmjs.org/:_authToken={tokens.npm_token()}"
        assert _messages(".npmrc", line) == ["npm access token detected"]

    def test_pypi_token(self) -> None:
        (finding,) = _run(added_file(".pypirc", [f"password = {tokens.pypi_token()}"]))
        assert finding.message == "PyPI API token detected"
        assert finding.snippet == "password = pypi****"

    @pytest.mark.parametrize(
        "line",
        [
            "pip install pypi-server",
            "glpat-short",
            "npm_config_registry=https://registry.npmjs.org",
        ],
    )
    def test_lookalikes_are_not_tokens(self, line: str) -> None:
        assert _messages("notes.txt", line) == []


class TestCloudServiceKeys:
    def test_google_api_key(self) -> None:
        line = f'const maps = {{ key: "{tokens.google_api_key()}" }};'
        assert _messages("maps.js", line) == ["Google API key detected"]

    def test_sendgrid_key(self) -> None:
        line = f"SENDGRID_API_KEY={tokens.sendgrid_key()}"
        assert _messages(".env", line) == ["SendGrid API key detected"]

    def test_twilio_key(self) -> None:
        line = f'client = Client("{tokens.twilio_key()}", secret)'
        assert _messages("sms.py", line) == ["Twilio API key detected"]

    def test_wrong_lengths_are_not_keys(self) -> None:
        assert _messages("maps.js", f'key: "{tokens.google_api_key()[:30]}"') == []
        assert _messages("sms.py", f'sid = "{tokens.twilio_key()}0"') == []
        assert _messages("mail.py", f'key = "{tokens.sendgrid_key()[:40]}"') == []

    def test_upper_case_hex_is_not_a_twilio_key(self) -> None:
        assert _messages("sms.py", f'sid = "{tokens.twilio_key().upper()}"') == []


class TestAiProviderKeys:
    @pytest.mark.parametrize("prefix", ["sk-", "sk-proj-", "sk-svcacct-"])
    def test_openai_key(self, prefix: str) -> None:
        line = f'client = OpenAI(api_key="{tokens.openai_key(prefix=prefix)}")'
        assert _messages("chat.py", line) == ["OpenAI API key detected"]

    def test_anthropic_key(self) -> None:
        (finding,) = _run(added_file(".env", [f"ANTHROPIC_API_KEY={tokens.anthropic_key()}"]))
        assert finding.message == "Anthropic API key detected"
        assert finding.snippet == "ANTHROPIC_API_KEY=sk-a****"

    def test_hugging_face_token(self) -> None:
        line = f"login(token='{tokens.hugging_face_token()}')"
        assert _messages("train.py", line) == ["Hugging Face token detected"]

    @pytest.mark.parametrize(
        "line",
        [
            "sk-this-is-just-a-css-class-name-with-many-parts",
            "model = 'sk-learn-pipeline-with-a-long-descriptive-name'",
            "hf_hub_download(repo_id, filename)",
        ],
    )
    def test_lookalikes_are_not_keys(self, line: str) -> None:
        assert _messages("train.py", line) == []


class TestJsonWebTokens:
    def test_token_in_a_header(self) -> None:
        line = f'headers = {{"Authorization": "Bearer {tokens.json_web_token()}"}}'
        (finding,) = _run(added_file("client.py", [line]))
        assert finding.message == "JSON Web Token detected"
        assert finding.snippet == 'headers = {"Authorization": "Bearer eyJh****"}'

    def test_two_segments_are_not_a_token(self) -> None:
        header, payload, _ = tokens.json_web_token().split(".")
        assert _messages("client.py", f'part = "{header}.{payload}"') == []

    def test_plain_base64_json_is_not_a_token(self) -> None:
        assert _messages("client.py", 'blob = "eyJhbGciOiJIUzI1NiJ9"') == []


class TestPasswordInUrl:
    @pytest.mark.parametrize(
        ("line", "snippet"),
        [
            (
                "DATABASE_URL=postgres://app:{}@db.internal:5432/prod",
                "DATABASE_URL=postgres://app:{}****@db.internal:5432/prod",
            ),
            (
                'engine = create_engine("mysql+pymysql://root:{}@10.0.0.5/shop")',
                'engine = create_engine("mysql+pymysql://root:{}****@10.0.0.5/shop")',
            ),
            ("REDIS=redis://:{}@cache:6379/0", "REDIS=redis://:{}****@cache:6379/0"),
            ("amqp://svc:{}@[::1]:5672", "amqp://svc:{}****@[::1]:5672"),
        ],
    )
    def test_password_is_reported_and_redacted(self, line: str, snippet: str) -> None:
        password = tokens.pseudo_random(16)
        (finding,) = _run(added_file("settings.env", [line.format(password)]))
        assert finding.message == "Password in URL detected"
        assert finding.snippet == snippet.format(password[:4])

    @pytest.mark.parametrize(
        "line",
        [
            "https://example.com/path?x=1",
            "git@github.com:owner/repo.git",
            "postgres://db.internal:5432/prod",
            "postgres://app@db.internal/prod",
            "see http://localhost:8080/admin@v2",
            "mailto:someone@example.com",
            "time 12:30:45@server",
        ],
    )
    def test_urls_without_a_password_are_ignored(self, line: str) -> None:
        assert _messages("notes.txt", line) == []

    @pytest.mark.parametrize("escape", ["%C3%B1", "%E2%82%AC", "%40%21"])
    def test_a_percent_encoded_password_is_not_a_batch_variable(self, escape: str) -> None:
        password = tokens.pseudo_random(8) + escape + tokens.pseudo_random(6, seed="tail")
        line = f"DATABASE_URL=postgres://app:{password}@db.internal:5432/prod"
        assert _messages("settings.env", line) == ["Password in URL detected"]

    def test_provider_token_as_password_keeps_its_own_name(self) -> None:
        line = f"https://oauth2:{tokens.gitlab_token()}@gitlab.com/group/project.git"
        assert _messages("ci.sh", line) == ["GitLab token detected"]


class TestPlaceholders:
    @pytest.mark.parametrize(
        "line",
        [
            "AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE",
            "AWS_ACCESS_KEY_ID=AKIA" + "X" * 16,
            "GITHUB_TOKEN=ghp_" + "x" * 36,
            "GITHUB_TOKEN=ghp_" + "0123456789" * 4,
            "STRIPE_KEY=sk_live_" + "your" + "A1b2" * 6,
            "DATABASE_URL=postgres://postgres:postgres@localhost:5432/app",
            "DATABASE_URL=postgres://app:password@localhost/app",
            "DATABASE_URL=postgres://app:${DB_PASSWORD}@db/app",
            "DATABASE_URL=postgres://app:<password>@db/app",
            "DATABASE_URL=mysql://user:changeme@db/app",
            "amqp://guest:guest@rabbit:5672",
        ],
    )
    def test_placeholder_values_are_not_reported(self, line: str) -> None:
        assert _messages("docs/setup.md", line) == []

    def test_real_token_next_to_a_placeholder_is_still_reported(self) -> None:
        line = f"keys = ['AKIAIOSFODNN7EXAMPLE', '{tokens.aws_access_key_id()}']"
        (finding,) = _run(added_file("config.py", [line]))
        assert finding.snippet == "keys = ['AKIAIOSFODNN7EXAMPLE', 'AKIA****']"

    def test_private_key_header_is_never_a_placeholder(self) -> None:
        assert _messages("id_rsa", tokens.private_key_header()) == ["Private key detected"]
