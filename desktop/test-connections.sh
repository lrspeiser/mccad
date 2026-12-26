#!/bin/bash
# Provide the packaged Engine folder (or a staging Engine built from this checkout).
set -euo pipefail
cd "$(dirname "$0")/.."
engine=${1:?Supply the absolute path to Engine}
dest=${2:?Supply a new output directory}
umask 077
mkdir "$dest"
dest=$(cd "$dest" && pwd)
ln -s "$engine" "$dest/Engine"
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$dest/Entry.swift"
sources=()
for file in desktop/Sources/*.swift;do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
swiftc -j 4 -swift-version 5 -parse-as-library desktop/tests/ConnectionsCheck.swift "$dest/Entry.swift" "${sources[@]}" -o "$dest/test"
MCCAD_OUT="$dest/workspace" "$dest/test" --test-connections "$dest"
