#!/bin/bash
# Opt-in live regression. Sends two test prompts through the Mac app's ChatGPT provider.
# Uses a throwaway signed copy and a fresh workspace. Never replaces the installed app.
set -euo pipefail
cd "$(dirname "$0")/.."
app="${1:?Pass an Outpace.app built from this checkout}"
dest="${2:?Pass an unused output directory}"
mkdir "$dest"
dest=$(cd "$dest" && pwd)
copy="$dest/Check.app"
cp -cR "$app" "$copy"
/usr/libexec/PlistBuddy -c 'Set :CFBundleIdentifier com.mccad.flow-qa' "$copy/Contents/Info.plist"
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$dest/Entry.swift"
sources=()
for file in desktop/Sources/*.swift; do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
if grep -q 'var workspace = OutpaceWorkspace(' desktop/Sources/Main.swift; then
    sources+=(-DOUTPACE_STUDIO)
fi
exe="$copy/Contents/MacOS/McCAD"
swiftc -swift-version 5 -parse-as-library "${sources[@]}" desktop/tests/FlowChat.swift "$dest/Entry.swift" -o "$exe"
codesign --force --sign - "$copy"
mkdir -p "$dest/workspace/desktop" "$dest/studio"
cd "$dest"
env -u PYTHONPATH -u OPENAI_API_KEY -u CODEX_API_KEY -u CARGO_TARGET_DIR \
    PATH="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin" \
    MCCAD_STUDIO_DIR="$dest/studio" MCCAD_OUT="$dest/workspace" "$exe" --verify-goal "$dest"
