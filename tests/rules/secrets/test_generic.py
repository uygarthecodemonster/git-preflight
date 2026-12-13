"""Tests for PF002, the generic credential assignment rule."""

from __future__ import annotations

import base64

import pytest

from preflight.findings import Finding, Severity
from preflight.models import DiffFile
from preflight.rules import RuleContext
from preflight.rules.secrets import GenericSecretRule
from preflight.rules.secrets.generic import allows_bare_values, is_secret_name
from tests import tokens
from tests.helpers import added_file, modified_file

SECRET = tokens.pseudo_random(20)


def _run(file: DiffFile) -> list[Finding]:
    return list(GenericSecretRule().check_file(file, RuleContext(files=(file,))))


def _keys(path: str, line: str) -> list[str]:
    prefix, suffix = "Hardcoded credential assigned to '", "'"
    return [
        finding.message.removeprefix(prefix).removesuffix(suffix)
        for finding in _run(added_file(path, [line]))
    ]


def test_finding_shape_and_redaction() -> None:
    (finding,) = _run(added_file("settings.py", [f'DB_PASSWORD = "{SECRET}"']))
    assert finding.rule_id == "PF002"
    assert finding.severity is Severity.ERROR
    assert finding.line == 1
    assert finding.message == "Hardcoded credential assigned to 'DB_PASSWORD'"
    assert finding.snippet == f'DB_PASSWORD = "{SECRET[:4]}****"'
    assert SECRET not in str(finding)


@pytest.mark.parametrize(
    ("path", "template", "key"),
    [
        ("settings.py", 'password = "{}"', "password"),
        ("settings.py", "API_KEY = '{}'", "API_KEY"),
        ("settings.py", 'client_secret: str = "{}"', "client_secret"),
        ("settings.py", 'connect(host, password="{}")', "password"),
        ("settings.py", 'config["auth_token"] = "{}"', "auth_token"),
        ("settings.py", 'os.environ.setdefault("SECRET_KEY", "x"); secret = "{}"', "secret"),
        ("app.js", 'const apiKey = "{}";', "apiKey"),
        ("app.js", "const cfg = {{ accessKey: `{}` }};", "accessKey"),
        ("app.ts", 'private readonly clientSecret: string = "{}";', "clientSecret"),
        ("main.go", 'password := "{}"', "password"),
        ("app.rb", "config = {{ :api_key => '{}' }}", "api_key"),
        ("config.json", '  "privateKey": "{}",', "privateKey"),
        ("config.toml", 'signing_key = "{}"', "signing_key"),
        ("config.yaml", "db_password: {}", "db_password"),
        ("config.yml", 'passwd: "{}"', "passwd"),
        (".env", "SECRET_KEY={}", "SECRET_KEY"),
        # a shell command that sets a variable or passes an option
        ("ci.sh", "PGPASSWORD={} psql -h db -U app", "PGPASSWORD"),
        ("ci.yml", "  - run: docker run -e DB_USER=app -e DB_PASSWORD={} -d db", "DB_PASSWORD"),
        ("run.sh", '  -e "ELASTIC_PASSWORD={}" \\', "ELASTIC_PASSWORD"),
        ("backup.bat", "mysqldump -u app --password={} app > app.sql", "password"),
        (".env.production", "SMTP_PASSWORD={}", "SMTP_PASSWORD"),
        ("deploy.sh", "export API_TOKEN={}", "API_TOKEN"),
        ("app.properties", "spring.datasource.password={}", "spring.datasource.password"),
        ("Dockerfile", "ENV NPM_TOKEN={}", "NPM_TOKEN"),
        ("setup.cfg", "passphrase = {}  ; rotate yearly", "passphrase"),
        ("env.example", "SMTP_PASSWORD={}", "SMTP_PASSWORD"),
        ("config/app.ini.dist", "db_password = {}", "db_password"),
        ("my.cnf", "password={}", "password"),
        ("deploy.bat", "SET API_TOKEN={}", "API_TOKEN"),
        ("README.md", 'credentials = "{}"', "credentials"),
        ("deploy.py", "cmd = \"mysql --password='{}'\"", "password"),
    ],
)
def test_flagged(path: str, template: str, key: str) -> None:
    assert _keys(path, template.format(SECRET)) == [key]


@pytest.mark.parametrize(
    ("path", "line"),
    [
        # references, not literals
        ("settings.py", 'password = os.environ["DB_PASSWORD"]'),
        ("settings.py", "password = get_password(user)"),
        ("settings.py", "api_key = settings.API_KEY"),
        ("settings.py", 'token = f"{prefix}{value}"'),
        ("app.js", "const apiKey = process.env.API_KEY;"),
        ("app.js", "const token = `${session.token}`;"),
        ("deploy.sh", "export API_TOKEN=$CI_API_TOKEN"),
        ("deploy.sh", "export API_TOKEN=$(vault read -field=token secret/ci)"),
        ("config.yaml", "password: ${DB_PASSWORD}"),
        ("config.yaml", "token: {{ secrets.deploy_token }}"),
        ("ci.yml", "NPM_TOKEN: ${{ secrets.NPM_TOKEN }}"),
        # placeholders
        ("settings.py", 'password = "changeme"'),
        ("settings.py", 'api_key = "your-api-key-here"'),
        ("settings.py", 'api_key = "<API_KEY>"'),
        ("settings.py", 'secret = "xxxxxxxxxxxxxxxx"'),
        ("settings.py", 'password = "password123"'),
        ("settings.py", 'token = "test-token-1234"'),
        ("settings.py", 'secret_key = "dev-secret-key-1"'),
        (".env.example", "API_KEY=replace-me-1234"),
        # too short, empty, or not a string
        ("settings.py", 'password = ""'),
        ("settings.py", 'password = "abc123"'),
        ("settings.py", "password = None"),
        ("settings.py", "max_tokens = 4096000000"),
        ("config.yaml", "token_ttl_seconds: 86400000"),
        # words and identifiers
        ("settings.py", 'password = "correcthorsebattery"'),
        ("settings.py", 'token_type = "bearer_token_v2"'),
        ("settings.py", 'secret = "production-database"'),
        ("app.js", 'const password = "Please enter it";'),
        ("app.js", 'label = { password: "Wachtwoord" };'),
        ("app.js", 'label = { password: "Lösenord1" };'),
        ("i18n/is.json", '  "lockRoomPassword": "Lykilorð",'),
        ("i18n/ja.json", '  "sessionToken": "セッショントークン",'),
        ("policy.json", '  "GetAccessKeyLastUsed": "iam:GetAccessKeyLastUsed",'),
        ("app.js", "var DATA_API_KEY = '.data-api';"),
        # metadata about a secret, not the secret
        ("settings.py", 'PASSWORD_FILE = "/run/secrets/db-password-1"'),
        ("settings.py", 'token_url = "https://auth.example.com/oauth2/v1/token"'),
        ("settings.py", 'api_key_header = "X-Api-Key-V2"'),
        ("settings.py", 'password_field = "input#pw-1234"'),
        ("settings.py", 'secret_name = "prod/db/primary-2024"'),
        ("settings.py", 'password_hash = "5f4dcc3b5aa765d61d8327deb882cf99"'),  # gitleaks:allow
        ("app.ts", 'const tokenEndpoint = "https://login.example.com/v2/token";'),
        ("app.ts", 'const passwordRegex = "^(?=.*[0-9]).{8,64}$";'),
        ("k8s.yaml", "secretKeyRef: db-credentials-v2"),
        # the name only resembles a credential word
        ("settings.py", 'tokenizer = "bert-base-uncased-v2"'),
        ("settings.py", 'secretary = "j.smith-0042@corp"'),
        ("settings.py", 'keyboard_layout = "qwerty-us-104"'),
        ("settings.py", 'author = "j.smith-0042@corp"'),
        # locations
        ("settings.py", 'private_key = "/etc/ssl/private/server-2024.key"'),
        ("settings.py", 'credentials = "arn:aws:iam::123456789012:role/app"'),
        ("settings.py", 'credentials = "s3://bucket-2024/creds.json"'),
        ("application.yml", "  private.key: classpath:app.key"),
        ("application.properties", "rsa.private-key=classpath:certs/private.pem"),
        ("application.properties", "jwt.private.key=file:/etc/keys/app.key"),
        ("Config.java", 'String privateKey = "classpath*:keys/app.key";'),
        # permissions, not credentials
        ("config.yaml", "  token_scopes: 'read:org'"),
        ("app.js", 'const TOKEN_SCOPES = "read:user";'),
        # a credential word inside a string, followed by another string
        ("Model.java", 'sb.append("TrustPassword: ").append("***Sensitive.Data***");'),
        ("app.py", 'log("password: ") + str("Zx81kq02mvB7")'),
        # comparisons are not assignments
        ("settings.py", 'if password == "hunter2hunter2":'),
        ("settings.py", 'assert token != "Zx81kq02mvB7"'),
        # unquoted values in code are expressions
        ("settings.py", "password = hunter2hunter2"),
        ("main.go", "password := cfg.Hunter2Value9"),
        ("settings.py", "connect(password=cfg.Hunter2Value9, host=h)"),
        # shell and batch variables
        ("run.sh", "API_TOKEN=${API_TOKEN:-dev} ./run"),
        ("run.sh", "TOKEN=$(cat /run/secrets/token) ./run"),
        ("setup.bat", "set passwd=%RANDOM%@%RANDOM% & call setup"),
        ("setup.bat", "SET DB_PASSWORD=%1 && call migrate"),
    ],
)
def test_not_flagged(path: str, line: str) -> None:
    assert _keys(path, line) == []


@pytest.mark.parametrize(
    "line",
    [
        "auth_token: 'kestrel:harbourmaster'",
        'password = "admin:hunterhunter"',
        'secret = "granite:willow:ember"',
    ],
)
def test_letters_joined_by_a_colon_are_not_taken_for_words(line: str) -> None:
    assert len(_keys("settings.py", line)) == 1


@pytest.mark.parametrize(
    "value", ["iam:GetAccessKeyLastUsed", "s:PutObject", ":symbol", "sts:AssumeRole"]
)
def test_a_policy_action_name_is_taken_for_words(value: str) -> None:
    assert _keys("policy.json", f'  "secret": "{value}",') == []


def test_every_credential_on_a_line_is_reported() -> None:
    other = tokens.pseudo_random(16, seed="other")
    line = f'creds = {{"user": "admin", "password": "{SECRET}", "api_key": "{other}"}}'
    findings = _run(added_file("settings.py", [line]))
    assert _keys("settings.py", line) == ["password", "api_key"]
    assert SECRET not in str(findings)
    assert other not in str(findings)


def test_value_already_named_by_a_token_pattern_is_left_to_pf001() -> None:
    line = f'STRIPE_API_KEY = "{tokens.stripe_key()}"'
    assert _run(added_file("settings.py", [line])) == []


def test_known_token_elsewhere_on_the_line_is_redacted_in_the_snippet() -> None:
    line = f'creds = dict(password="{SECRET}", stripe="{tokens.stripe_key()}")'
    (finding,) = _run(added_file("settings.py", [line]))
    assert finding.snippet == f'creds = dict(password="{SECRET[:4]}****", stripe="sk_l****")'


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_auth.py",
        "src/auth/login_test.go",
        "web/src/__tests__/login.js",
        "tests/fixtures/settings.env",
        "package-lock.json",
        "poetry.lock",
    ],
)
def test_test_files_and_lockfiles_are_skipped(path: str) -> None:
    assert _run(added_file(path, [f'password = "{SECRET}"', f"PASSWORD={SECRET}"])) == []


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/test_auth.py", 1),
        ("src/auth/login_test.go", 1),
        ("tests/fixtures/settings.env", 2),
        ("package-lock.json", 0),
        ("poetry.lock", 0),
    ],
)
def test_include_tests_checks_test_files_but_not_lockfiles(path: str, expected: int) -> None:
    file = added_file(path, [f'password = "{SECRET}"', f"PASSWORD={SECRET}"])
    context = RuleContext(files=(file,), include_tests=True)
    assert len(list(GenericSecretRule().check_file(file, context))) == expected


def test_only_added_lines_are_checked() -> None:
    line = f'password = "{SECRET}"'
    assert _run(modified_file("settings.py", context=[line], removed=[line], added=["x = 1"])) == []


@pytest.mark.parametrize(
    "name",
    [
        "password", "DB_PASSWORD", "dbPassword", "api-key", "apiKey", "APIKEY", "auth.token",
        "PWD", "password1", "new_password2", "DB_PASS", "smtp-pass", "PGPASSWORD", "apitoken",
        "clientsecret", "SECRETKEY", "accesskey", "user.privatekey", "token2",
    ],
)  # fmt: skip
def test_secret_names(name: str) -> None:
    assert is_secret_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "passwordless", "tokens_used", "TokenType", "api_key_id", "keystore", "compass", "x", "_",
        "bypass", "passport", "pass_count", "tokenizer", "secretary", "pgpassword_file",
        "detokenize", "passes",
    ],
)  # fmt: skip
def test_non_secret_names(name: str) -> None:
    assert not is_secret_name(name)


@pytest.mark.parametrize(
    "path",
    [
        ".env", ".env.local", "conf/app.yaml", "run.sh", "Dockerfile", "my.cnf", "backup.bat",
        "setup.CMD", "config.yml.example", "env.example", "app.ini.dist", "deploy/env.sample",
        "settings.conf.template",
    ],
)  # fmt: skip
def test_files_with_bare_values(path: str) -> None:
    assert allows_bare_values(path)


@pytest.mark.parametrize(
    "path",
    [
        "app.py", "main.go", "config.json", "config.toml", "README.md", "settings.py.example",
        "config.json.dist", "docs.md.template",
    ],
)  # fmt: skip
def test_files_without_bare_values(path: str) -> None:
    assert not allows_bare_values(path)


def _basic(user: str, password: str) -> str:
    return base64.b64encode(f"{user}:{password}".encode()).decode()


BEARER = tokens.pseudo_random(32, seed="bearer")


@pytest.mark.parametrize(
    ("path", "line"),
    [
        ("api.md", f"Authorization: Basic {_basic('deploy', SECRET)}"),
        ("client.py", f'headers = {{"Authorization": "Basic {_basic("ci-bot", SECRET)}"}}'),
        ("ci.yml", f"      - Basic {_basic('ape', SECRET)}"),
        ("call.sh", f'curl -H "Authorization: Bearer {BEARER}" https://api.internal/v1'),
        ("Client.cs", f'var token = "Bearer {BEARER}";'),
        ("client.js", f"fetch(url, {{ headers: {{ authorization: 'bearer {BEARER}' }} }})"),
    ],
)
def test_authorization_header_values_are_flagged(path: str, line: str) -> None:
    assert _keys(path, line) == ["Authorization"]


@pytest.mark.parametrize(
    "line",
    [
        "Basic usage of the client is shown below.",
        "Authorization: Basic <credentials>",
        f"Authorization: Basic {_basic('user', 'pass')}",
        f"Authorization: Basic {_basic('user', 'changeme')}",
        f"Authorization: Basic {_basic('user', 'x1')}",
        "Authorization: Basic " + base64.b64encode(b"no-colon-here").decode(),
        "Authorization: Bearer <token>",
        "Authorization: Bearer ${ACCESS_TOKEN}",
        "Authorization: Bearer YOUR_ACCESS_TOKEN_HERE",
        "Bearer authentication sends the token in a header.",
        "Authorization: Bearer abc123",
        "Authorization: Bearer " + "a" * 40,
    ],
)
def test_authorization_header_placeholders_are_not_flagged(line: str) -> None:
    assert _keys("api.md", line) == []


def test_header_value_is_redacted_and_reported_once() -> None:
    line = f'auth_token = "Bearer {BEARER}"'
    (finding,) = _run(added_file("settings.py", [line]))
    assert BEARER not in str(finding)


@pytest.mark.parametrize(
    ("path", "template", "key"),
    [
        ("client.py", 'url = f"https://api.internal/v1?access_token={}&p={{p}}"', "access_token"),
        ("README.md", "    curl 'https://hooks.internal/bot?token={}&channel=%23ops'", "token"),
        ("Auth.java", 'String body = "grant_type=password&client_secret={}";', "client_secret"),
        ("totp.rb", "uri = 'otpauth://totp/app:ada?secret={}&issuer=app'", "secret"),
        ("links.html", '<a href="https://share.internal/s/abc?password={}">files</a>', "password"),
    ],
)  # fmt: skip
def test_credentials_in_query_strings_are_flagged(path: str, template: str, key: str) -> None:
    assert _keys(path, template.format(SECRET)) == [key]


@pytest.mark.parametrize(
    "line",
    [
        'url = "https://api.internal/v1?token=" + token',
        'url = f"https://api.internal/v1?token={token}&page=2"',
        "    curl 'https://api.internal/v1?api_key=YOUR_API_KEY'",
        "    curl 'https://api.internal/v1?api_key=<your-key>'",
        'url = "https://api.internal/v1?token_type=bearer-v2&page=2"',
        'url = "https://login.internal/oauth?response_type=token&client_id=web-app-42"',
        'url = "https://api.internal/v1?password_reset=true&user=ada-lovelace-42"',
    ],
)
def test_query_parameters_without_a_credential_are_not_flagged(line: str) -> None:
    assert _keys("client.py", line) == []
