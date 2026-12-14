#!/bin/bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
version=2.11.0
digest=34940e60a4f8a0b1c3bcbb8a6ecc15a0708b55d0b667e9a3bfc732df354bb89e
cache="$repo/.tools/mac-build"
release="$cache/sparkle-$version"
mkdir -p "$cache"
if [[ ! -x "$release/bin/sign_update" ]]; then
    stage=$(mktemp -d "$cache/.sparkle.XXXXXXXX")
    trap 'rm -rf "$stage"' EXIT
    archive="Sparkle-$version.tar.xz"
    curl --fail --silent --show-error --location --retry 3 \
        "https://github.com/sparkle-project/Sparkle/releases/download/$version/$archive" \
        --output "$stage/$archive"
    (cd "$stage" && printf '%s  %s\n' "$digest" "$archive" | shasum -a 256 -c - >&2)
    mkdir "$stage/extracted"
    tar -xJf "$stage/$archive" -C "$stage/extracted"
    if [[ ! -d "$release" ]]; then
        mv "$stage/extracted" "$release"
    fi
fi
printf '%s\n' "$release"
