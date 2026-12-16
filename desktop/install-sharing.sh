#!/bin/bash
# Copy only verified arm64 artifacts. The enclosing app build signs each Mach-O.
set -euo pipefail
engine=${1:?Engine directory required}
link_dir=${GROTTO_LINK_DIR:?Point GROTTO_LINK_DIR at Grotto releases/link/0.3.5}
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
archive="${GH_CLI_ARCHIVE:-$temp/gh.zip}"
if [[ -z "${GH_CLI_ARCHIVE:-}" ]]; then
    curl --fail --silent --show-error --location --retry 3 --proto '=https' -o "$archive" \
        https://github.com/cli/cli/releases/download/v2.107.0/gh_2.107.0_macOS_arm64.zip
fi
verify() {
    [[ "$(shasum -a 256 "$1" | cut -d ' ' -f1)" == "$2" ]] || { echo "Unexpected checksum for $1" >&2; exit 1; }
}
verify "$archive" 91e143fc21df77ec3130b7e68711f71075dd6aae330296f25fc8819a2f574fbe
verify "$link_dir/grotto-link-darwin-arm64.gz" 4745ad617afcf82a158045bc412e6fc0bb3117fa8199ccc3b5c2979ac4b8a8e8
gzip -dc "$link_dir/grotto-link-darwin-arm64.gz" > "$temp/grotto-idle-link"
verify "$temp/grotto-idle-link" e360cd9f7b3458fb5e6176edbeb4672ea9a776242ff0d6c5f75ddb1da8743440
unzip -p "$archive" '*/bin/gh' > "$temp/gh"
unzip -p "$archive" '*/LICENSE' > "$temp/github-cli.txt"
mkdir -p "$engine/bin" "$engine/licenses"
install -m 755 "$temp/gh" "$temp/grotto-idle-link" "$engine/bin/"
install -m 644 "$temp/github-cli.txt" "$engine/licenses/github-cli.txt"
install -m 644 "$link_dir/NOTICE.txt" "$engine/licenses/grotto-link.txt"
