#!/bin/bash
# Compile a test-only entrypoint in a private copy. Never write to the installed app.
set -euo pipefail
cd "$(dirname "$0")/.."
app="${1:?supply the path to Outpace.app}"
dest="${2:?supply a new output directory}"
mkdir "$dest"
copy="$dest/Check.app"
cp -cR "$app" "$copy"
plist="$copy/Contents/Info.plist"
/usr/libexec/PlistBuddy -c 'Set :CFBundleIdentifier com.mccad.test-single-window' "$plist"
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$dest/Entry.swift"
sources=()
if [[ -d "$copy/Contents/Frameworks/Sparkle.framework" ]]; then
    # Match the build's header without checking the production feed from a test bundle.
    /usr/libexec/PlistBuddy -c 'Set :SUEnableAutomaticChecks false' "$plist"
    sources+=(-F "$copy/Contents/Frameworks" -framework Sparkle -Xlinker -rpath -Xlinker '@loader_path/../Frameworks')
fi
for file in desktop/Sources/*.swift;do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
exe="$copy/Contents/MacOS/McCAD"
swiftc -j 4 -swift-version 5 -parse-as-library "${sources[@]}" desktop/verify-workspace.swift "$dest/Entry.swift" -o "$exe"
codesign --force --sign - "$copy"
export MCCAD_OUT="$dest/workspace"
export MCCAD_STUDIO_DIR="$dest/studies"
mkdir -p "$MCCAD_OUT" "$MCCAD_STUDIO_DIR"
if [[ -n "${OUTPACE_TEST_CACHE:-}" ]]; then
    mkdir "$MCCAD_STUDIO_DIR/assets"
    ditto "$OUTPACE_TEST_CACHE/kitbot" "$MCCAD_STUDIO_DIR/assets/kitbot"
fi
"$exe" --verify-workspace "$dest"
if [[ "${OUTPACE_TEST_FILES:-}" == 1 ]]; then
    OUTPACE_TEST_FILES=restore "$exe" --verify-workspace "$dest"
fi
