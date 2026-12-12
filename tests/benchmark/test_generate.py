"""Tests for the benchmark's template renderer."""

from __future__ import annotations

import re

import pytest

from benchmark.generate import GENERATORS, TemplateError, render
from preflight.rules.secrets.tokens import find_known_tokens
from tests import tokens


def test_text_without_placeholders_is_unchanged() -> None:
    text = "password = os.environ['DB_PASSWORD']  # 100%% safe\n"
    assert render(text, "case") == text


def test_rendering_is_deterministic() -> None:
    template = "TOKEN=%%github_token%% KEY=%%random(40)%%"
    assert render(template, "case") == render(template, "case")


def test_seed_changes_the_values() -> None:
    assert render("%%random(40)%%", "one") != render("%%random(40)%%", "two")


def test_repeated_placeholders_get_different_values() -> None:
    first, second = render("%%random(40)%% %%random(40)%%", "case").split()
    assert first != second


@pytest.mark.parametrize(
    ("template", "pattern"),
    [
        ("%%random(40)%%", r"[A-Za-z0-9]{40}"),
        ("%%random%%", r"[A-Za-z0-9]{32}"),
        ("%%base64(86)%%", r"[A-Za-z0-9+/]{86}"),
        ("%%hex(64)%%", r"[0-9a-f]{64}"),
        ("%%digits(12)%%", r"[0-9]{12}"),
        ("%%upper(10)%%", r"[A-Z0-9]{10}"),
        ("%%password(16)%%", r"\S{16}"),
        ("%%uuid%%", r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-a[0-9a-f]{3}-[0-9a-f]{12}"),
        ("%%repeat(x,36)%%", r"x{36}"),
        ("%%aws_secret_access_key%%", r"[A-Za-z0-9+/]{40}"),
        ("%%pem_body(3)%%", r"(?:[A-Za-z0-9+/]{64}\n){2}[A-Za-z0-9+/]{64}"),
    ],
)
def test_raw_generators(template: str, pattern: str) -> None:
    assert re.fullmatch(pattern, render(template, "case"))


def test_password_has_every_character_class() -> None:
    value = render("%%password(16)%%", "case")
    assert any(char.islower() for char in value)
    assert any(char.isupper() for char in value)
    assert any(char.isdigit() for char in value)
    assert any(not char.isalnum() for char in value)


@pytest.mark.parametrize(
    ("template", "name"),
    [
        ("%%aws_access_key_id%%", "AWS access key ID"),
        ("%%github_token%%", "GitHub token"),
        ("%%github_token(o)%%", "GitHub token"),
        ("%%github_fine_grained_token%%", "GitHub fine-grained token"),
        ("%%stripe_key%%", "Stripe API key"),
        ("%%stripe_key(rk)%%", "Stripe API key"),
        ("%%stripe_webhook_secret%%", "Stripe webhook secret"),
        ("%%slack_token%%", "Slack token"),
        ("%%slack_webhook_url%%", "Slack webhook URL"),
        ("%%gitlab_token%%", "GitLab token"),
        ("%%npm_token%%", "npm"),
        ("%%pypi_token%%", "PyPI"),
        ("%%google_api_key%%", "Google API key"),
        ("%%sendgrid_key%%", "SendGrid"),
        ("%%twilio_key%%", "Twilio"),
        ("%%openai_key%%", "OpenAI"),
        ("%%anthropic_key%%", "Anthropic"),
        ("%%hugging_face_token%%", "Hugging Face"),
        ("%%json_web_token%%", "JSON Web Token"),
    ],
)
def test_provider_generators_produce_the_real_format(template: str, name: str) -> None:
    (match,) = find_known_tokens(f'value = "{render(template, "case")}"')
    assert name in match.name


def test_private_key_block() -> None:
    lines = render("%%private_key(EC,2)%%", "case").splitlines()
    header = tokens.private_key_header("EC")
    assert lines[0] == header
    assert lines[-1] == header.replace("BEGIN", "END")
    assert len(lines) == 4


def test_stripe_publishable_key() -> None:
    assert render("%%stripe_key(pk)%%", "case").startswith("pk_live_")


def test_aws_documentation_values_are_fixed() -> None:
    assert render("%%aws_example_key%%", "a") == render("%%aws_example_key%%", "b")
    assert render("%%aws_example_key%%", "a").endswith("EXAMPLE")
    assert render("%%aws_example_secret%%", "a").endswith("EXAMPLEKEY")


def test_unknown_generator_is_an_error() -> None:
    with pytest.raises(TemplateError, match="unknown generator 'nope'"):
        render("%%nope%%", "case")


def test_bad_arguments_are_an_error() -> None:
    with pytest.raises(TemplateError, match="bad arguments for 'random'"):
        render("%%random(many)%%", "case")
    with pytest.raises(TemplateError, match="bad arguments for 'uuid'"):
        render("%%uuid(1,2)%%", "case")


def test_every_generator_runs_with_its_defaults() -> None:
    needs_arguments = {"repeat"}
    for name in GENERATORS:
        if name not in needs_arguments:
            assert render(f"%%{name}%%", "case")


@pytest.mark.parametrize(
    ("template", "shape"),
    [
        ("%%anthropic_key%%", r"sk-ant-api03-[A-Za-z0-9]{93}AA"),
        ("%%openai_key%%", r"sk-proj-[A-Za-z0-9]{74}T3BlbkFJ[A-Za-z0-9]{74}"),
    ],
)
def test_keys_have_the_shape_other_scanners_expect(template: str, shape: str) -> None:
    """Stricter than preflight's own patterns, on purpose.

    gitleaks matches these lengths exactly. A looser fake would be a secret
    that only preflight can find, which would flatter it in the comparison.
    """
    assert re.fullmatch(shape, render(template, "seed"))
