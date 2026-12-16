#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
dest="${1:?supply an output directory}"
mkdir -p "$dest"
dest=$(cd "$dest" && pwd)
export MCCAD_OUT="$dest/workspace" MCCAD_STUDIO_DIR="$dest/studies"
mkdir -p "$MCCAD_OUT" "$MCCAD_STUDIO_DIR"
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$dest/Entry.swift"
sources=()
for file in desktop/Sources/*.swift;do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
swiftc -j 4 -swift-version 5 -parse-as-library "${sources[@]}" desktop/tests/GoalDesignCheck.swift "$dest/Entry.swift" -o "$dest/verify"
"$dest/verify" --goal-design-check "$dest"
