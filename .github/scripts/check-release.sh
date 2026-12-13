#!/usr/bin/env bash
# Checks that a release tag, the package version and the changelog agree,
# and that GitHub's pre-release flag matches the version.
# Usage: check-release.sh TAG [PRERELEASE]   (for example v0.1.0 false)
set -euo pipefail

tag="${1:?usage: check-release.sh TAG [PRERELEASE]}"
prerelease="${2:-false}"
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
# PyPI decides from the version alone whether a release is a pre-release
# (PEP 440: 1.0a1, 1.0b2, 1.0rc1, 1.0.dev3), and it never takes the same
# version twice. A final version published from a GitHub pre-release would
# go out as final and could not be replaced, so the two must agree.
if [[ "$version" =~ (a|b|rc)[0-9]+$|\.dev[0-9]+$ ]]; then
    is_prerelease=true
else
    is_prerelease=false
fi
if [ "$prerelease" != "$is_prerelease" ]; then
    if [ "$prerelease" = true ]; then
        echo "::error::the GitHub release is marked as a pre-release, but $version is a final version; PyPI would publish it as final"
    else
        echo "::error::$version is a pre-release version, but the GitHub release is not marked as a pre-release"
    fi
    exit 1
fi
echo "Tag $tag, package version $version and CHANGELOG.md agree; pre-release: $is_prerelease."
