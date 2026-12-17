#!/bin/bash
# Exercise the packaged form and the current SwiftUI source with an isolated Outpace MCP server.
set -euo pipefail
cd "$(dirname "$0")/.."
app="${1:-/Applications/Outpace.app}"
dest="${2:?supply a new output directory}"
test -x "$app/Contents/MacOS/McCAD"
app=$(cd "$app" && pwd)
mkdir "$dest"
dest=$(cd "$dest" && pwd)
ln -s "$app/Contents/Resources/Engine" "$dest/Engine"
swiftc -swift-version 5 -parse-as-library desktop/tests/MultilineCheck.swift -o "$dest/fields"
"$dest/fields" "$dest/Engine/mccad/studio/goals.html"
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$dest/Entry.swift"
sources=()
for file in desktop/Sources/*.swift;do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
swiftc -j 5 -swift-version 5 -parse-as-library desktop/tests/EnvironmentCheck.swift "$dest/Entry.swift" "${sources[@]}" -o "$dest/test"
python desktop/tests/environment_mcp.py "$app" "$dest/test" "$dest/results"
python desktop/tests/environment_mcp.py "$app" "$dest/test" "$dest/parts" --with-cad
