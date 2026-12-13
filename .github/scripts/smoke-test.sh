#!/usr/bin/env bash
# Installs a built package into a fresh virtual environment and runs it.
# Usage: smoke-test.sh PACKAGE VERSION   (a wheel or an sdist, and 0.1.0)
set -euo pipefail

package="${1:?usage: smoke-test.sh PACKAGE VERSION}"
version="${2:?usage: smoke-test.sh PACKAGE VERSION}"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

python -m venv "$work/venv"
if [ -x "$work/venv/bin/python" ]; then
    bin="$work/venv/bin"
else
    bin="$work/venv/Scripts"
fi
"$bin/python" -m pip install --quiet --disable-pip-version-check "$package"

reported=$("$bin/preflight" --version)
if [ "$reported" != "git-preflight $version" ]; then
    echo "::error::$package: preflight --version printed '$reported', expected 'git-preflight $version'"
    exit 1
fi

# A staged password in a URL must block the commit (exit code 1). The
# password is made up here so that no file holds one, from a fixed seed so
# that every run checks the same value.
repo="$work/repo"
git init --quiet "$repo"
password=$("$bin/python" -c "import random, string; print(''.join(random.Random(7).choices(string.ascii_letters + string.digits, k=16)))")
printf 'DATABASE_URL=postgres://app:%s@db.internal:5432/prod\n' "$password" > "$repo/settings.env"
git -C "$repo" -c core.autocrlf=false add settings.env
status=0
(cd "$repo" && "$bin/preflight" check --format json > "$work/report.json") || status=$?
if [ "$status" -ne 1 ]; then
    echo "::error::$package: preflight check exited with $status on a staged password, expected 1"
    cat "$work/report.json"
    exit 1
fi
grep -q '"PF001"' "$work/report.json" || {
    echo "::error::$package: the report does not name PF001"
    cat "$work/report.json"
    exit 1
}
echo "$package: installs, reports version $version, and blocks a staged password."
