#!/usr/bin/env bash
# Checks that a release tag, the package version and the changelog agree.
# Usage: check-release.sh TAG   (for example v0.1.0)
set -euo pipefail

tag="${1:?usage: check-release.sh TAG}"
version=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' src/preflight/__init__.py)

if [ -z "$version" ]; then
    echo "::error::no __version__ found in src/preflight/__init__.py"
    exit 1
fi
if [ "$tag" != "v$version" ]; then
    echo "::error::the tag is $tag, but the package version is $version; the tag must be v$version"
    exit 1
fi
# A dated heading, as Keep a Changelog writes it: ## [0.1.0] - 2026-12-13
heading="^## \[${version//./\\.}\] - [0-9]{4}-[0-9]{2}-[0-9]{2}$"
if ! grep -Eq "$heading" CHANGELOG.md; then
    echo "::error::CHANGELOG.md has no dated heading for $version, such as: ## [$version] - YYYY-MM-DD"
    exit 1
fi
echo "Tag $tag, package version $version and CHANGELOG.md agree."
