#!/bin/bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
app=$1
identity=${MCCAD_MAC_SIGN_ID:--}
timestamp=--timestamp
plist="$repo/desktop/Info.plist"
mac_target=$(/usr/libexec/PlistBuddy -c 'Print LSMinimumSystemVersion' "$plist")
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$plist" "$app/Contents/Info.plist"
icon_work=$(mktemp -d)
trap 'rm -rf "$icon_work"' EXIT
iconset="$icon_work/OutpaceCAD.iconset"
mkdir -p "$iconset"
for size in 16 32 128 256 512; do
    source="$repo/desktop/Resources/OutpaceCAD.png"
    retina=$((size * 2))
    /usr/bin/sips -z "$size" "$size" "$source" --out "$iconset/icon_${size}x${size}.png" >/dev/null
    /usr/bin/sips -z "$retina" "$retina" "$source" --out "$iconset/icon_${size}x${size}@2x.png" >/dev/null
done
/usr/bin/iconutil -c icns "$iconset" -o "$app/Contents/Resources/OutpaceCAD.icns"
if [[ "$identity" == "-" ]]; then
    swiftc -j 4 -O -swift-version 5 -target "arm64-apple-macos$mac_target" \
        "$repo"/desktop/Sources/*.swift -o "$app/Contents/MacOS/McCAD"
    exit
fi

sparkle=$(/bin/bash "$repo/desktop/sparkle-release.sh")
frameworks="$app/Contents/Frameworks"
framework="$frameworks/Sparkle.framework"
if [[ -e "$framework" ]]; then
    printf 'Choose a bundle without an embedded Sparkle framework.\n' >&2
    exit 2
fi
mkdir -p "$frameworks"
swiftc -j 4 -O -swift-version 5 -target "arm64-apple-macos$mac_target" \
    -F "$sparkle" -framework Sparkle -Xlinker -rpath -Xlinker '@loader_path/../Frameworks' \
    "$repo"/desktop/Sources/*.swift -o "$app/Contents/MacOS/McCAD"
cp -R "$sparkle/Sparkle.framework" "$framework"
cp "$sparkle/LICENSE" "$app/Contents/Resources/Sparkle-LICENSE.txt"

for item in "$framework/Autoupdate" "$framework/Updater.app" "$framework"/XPCServices/*.xpc "$framework"; do
    /usr/bin/codesign --force --options runtime --preserve-metadata=entitlements \
        "$timestamp" --sign "$identity" "$item"
done
/usr/bin/codesign --verify --deep --strict "$framework"
