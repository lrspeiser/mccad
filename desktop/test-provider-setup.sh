#!/bin/bash
# Run first-launch smoke tests. --verify uses existing logins for one short Claude and Google check.
set -euo pipefail
cd "$(dirname "$0")/.."
app="${1:-/Applications/Outpace.app}"
dest="${2:?supply a new output directory}"
test -x "$app/Contents/MacOS/McCAD"
app=$(cd "$app" && pwd)
mkdir "$dest"
dest=$(cd "$dest" && pwd)
ln -s "$app/Contents/Resources/Engine" "$dest/Engine"
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$dest/Entry.swift"
sources=()
for file in desktop/Sources/*.swift;do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
swiftc -j 5 -swift-version 5 -parse-as-library desktop/tests/ProviderSetup.swift "$dest/Entry.swift" "${sources[@]}" -o "$dest/test"
python3 desktop/tests/provider_setup.py "$dest" "$app" "${3:-}"
