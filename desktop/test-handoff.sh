#!/bin/bash
# Run from the project virtual environment. No registered clients or browser sessions are opened.
set -euo pipefail
cd "$(dirname "$0")/.."
dest=$(mktemp -d)
trap 'rm -rf "$dest"' EXIT
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$dest/Entry.swift"
sources=()
for file in desktop/Sources/*.swift;do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
swiftc -j 5 -swift-version 5 -parse-as-library desktop/tests/HandoffCheck.swift "$dest/Entry.swift" "${sources[@]}" -o "$dest/test"
python desktop/tests/handoff.py "$dest"
