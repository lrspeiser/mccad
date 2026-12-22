#!/bin/bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
output=${1:-"$repo/.tools/mac-build/dist/Outpace.app"}
mkdir -p "$(dirname "$output")"
output="$(cd "$(dirname "$output")" && pwd)/$(basename "$output")"
if [[ -e "$output" ]]; then
    printf 'Choose a new output path. %s already exists.\n' "$output" >&2
    exit 2
fi
if [[ "$(uname -m)" != "arm64" ]]; then
    printf 'Build this app on an Apple silicon Mac.\n' >&2
    exit 2
fi
cd "$repo"
work="$repo/.tools/mac-build"
mkdir -p "$work"
portable_version=3.12.13
export UV_PYTHON_INSTALL_DIR="$work/python-source"
uv python install "$portable_version" --no-bin
python_binary=$(uv python find --managed-python "$portable_version")
python_root=$(cd "$(dirname "$python_binary")/.." && pwd)
requirements="$work/runtime-requirements.txt"
mac_target=$(/usr/libexec/PlistBuddy -c 'Print LSMinimumSystemVersion' "$repo/desktop/Info.plist")
uv export --locked --no-dev --extra motion --extra fea --extra vision --extra tracking --extra arena --extra metal --no-emit-project --format requirements-txt --output-file "$requirements" >/dev/null
packages="${MCCAD_MAC_SITE_PACKAGES:-}"
if [[ -z "$packages" ]]; then
    lock=$({ printf '%s\n' "$mac_target"; cat "$requirements"; } | shasum -a 256 | cut -c1-64)
    packages="$work/packages-$lock"
    if [[ ! -f "$packages/.installed" ]]; then
        temporary=$(mktemp -d "$work/.wheels.XXXXXXXX")
        trap 'rm -rf "$temporary"' EXIT
        MACOSX_DEPLOYMENT_TARGET="$mac_target" uv pip install --no-cache --link-mode copy \
            --require-hashes --python-platform aarch64-apple-darwin --python "$python_binary" \
            --target "$temporary" -r "$requirements"
        touch "$temporary/.installed"
        mv "$temporary" "$packages"
        trap - EXIT
    fi
fi
PATH="$HOME/.cargo/bin:$PATH" cargo build --locked --release
stage=$(mktemp -d "$(dirname "$output")/.mccad-app.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
"$repo/target/release/mccad-model" --schema > "$stage/model.json"
if ! cmp -s "$stage/model.json" "$repo/contracts/model.json"; then
    printf 'The built model schema differs from contracts/model.json.\n' >&2
    exit 1
fi
app="$stage/Outpace.app"
resources="$app/Contents/Resources"
engine="$resources/Engine"
mkdir -p "$app/Contents/MacOS" "$engine/target/release" "$engine/crates/model" "$resources/Samples"

/bin/bash "$repo/desktop/build-mac-ui.sh" "$app"
cp -cR "$python_root" "$engine/Python"
site="$engine/Python/lib/python3.12/site-packages"
mkdir -p "$site"
cp -cR "$packages"/. "$site/"
rm -f "$site/.installed"
rsync -a --exclude '__pycache__' "$repo/mccad/" "$engine/mccad/"
# Include the native Pymunk bridge in the same signing pass as the interpreter.
PYTHONPATH="$engine:$site" "$python_binary" -B -P -s "$repo/desktop/pack-solver.py" "$engine"
rsync -a --exclude "__pycache__" "$repo/grotto_sdk/" "$engine/grotto_sdk/"
if [[ -n "${MCCAD_MAC_SIGN_ID:-}" || -n "${GROTTO_LINK_DIR:-}" ]]; then
    bash "$repo/desktop/install-sharing.sh" "$engine"
fi
cp -cR "$repo/contracts" "$engine/"
cp -cR "$repo/crates/model/src" "$engine/crates/model/"
cp "$repo/uv.lock" "$repo/Cargo.lock" "$engine/"
cp "$repo/target/release/mccad-model" "$engine/target/release/"
# Optional self-contained simulator. Sign it with the other native engine binaries below.
if [[ -n "${MCCAD_MAC_NGSPICE:-}" ]]; then
    test -f "$MCCAD_MAC_NGSPICE" && test -x "$MCCAD_MAC_NGSPICE" || {
        printf 'Set MCCAD_MAC_NGSPICE to a standalone ngspice executable.\n' >&2
        exit 2
    }
    mkdir -p "$engine/bin"
    cp "$MCCAD_MAC_NGSPICE" "$engine/bin/ngspice"
fi
# Supply only standalone executables approved for distribution.
if [[ -n "${MCCAD_MAC_FFMPEG_DIR:-}" ]]; then
    mkdir -p "$engine/bin"
    for name in ffmpeg ffprobe; do
        test -x "$MCCAD_MAC_FFMPEG_DIR/$name"
        cp "$MCCAD_MAC_FFMPEG_DIR/$name" "$engine/bin/$name"
    done
fi
"$python_binary" "$repo/desktop/install_samples.py" "$repo" "$resources/Samples"

export MCCAD_OUT="$stage/probe"
"$app/Contents/MacOS/McCAD" --engine-check
"$app/Contents/MacOS/McCAD" --viewer-check

identity=${MCCAD_MAC_SIGN_ID:--}
timestamp=--timestamp
if [[ "$identity" == "-" ]]; then
    timestamp=--timestamp=none
fi
printf 'Signing native code and the finished bundle.\n'
export MCCAD_INTERNAL_SIGN_ID="$identity" MCCAD_INTERNAL_TIMESTAMP="$timestamp"
find "$engine" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -0100 \) -print0 |
    xargs -0 -n 1 -P 6 /bin/bash -c '
        if /usr/bin/file -b "$1" | /usr/bin/grep -q "Mach-O"; then
            /usr/bin/codesign --force --options runtime "$MCCAD_INTERNAL_TIMESTAMP" \
                --sign "$MCCAD_INTERNAL_SIGN_ID" "$1"
        fi
    ' mccad-sign
if [[ -n "${MCCAD_COMPONENT_TAG:-}" ]]; then
    "$python_binary" "$repo/desktop/pack-components.py" "$engine" "${output%/*}/$MCCAD_COMPONENT_TAG" "$MCCAD_COMPONENT_TAG"
fi
/usr/bin/codesign --force --options runtime "$timestamp" --sign "$identity" "$app"
/usr/bin/codesign --verify --deep --strict "$app"
if [[ -z "${MCCAD_COMPONENT_TAG:-}" ]]; then
    "$app/Contents/MacOS/McCAD" --engine-check
else
    "$app/Contents/MacOS/McCAD" --viewer-check
fi
mv "$app" "$output"
printf '%s\n' "$output"
