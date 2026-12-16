#!/bin/bash
# Opt-in developer demo. Uses one signed-in Codex turn on a private, isolated copy.
set -euo pipefail
umask 077
if [[ $# != 3 ]]; then
  echo "Usage: $0 /path/to/Outpace.app /path/to/test.step /path/to/new-output" >&2
  exit 2
fi
repo=$(cd "$(dirname "$0")/.." && pwd)
runtime=$(cd "$1/Contents/Resources" && pwd)
file=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
test -f "$file" && test -x "$runtime/Engine/Python/bin/python3.12"
cmp "$runtime/Engine/uv.lock" "$repo/uv.lock"
cmp "$runtime/Engine/Cargo.lock" "$repo/Cargo.lock"
command -v ffmpeg >/dev/null
command -v ffprobe >/dev/null
mkdir -m 700 "$3"
dest=$(cd "$3" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
app="$work/Outpace.app"
engine="$app/Contents/Resources/Engine"
cd "$repo"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp desktop/Info.plist "$app/Contents/"
cp -cR "$runtime/Engine" "$runtime/Samples" "$app/Contents/Resources/"
rsync -a --exclude '__pycache__' mccad/ "$engine/mccad/"
rsync -a contracts/ "$engine/contracts/"
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$work/Entry.swift"
sources=()
for file_name in desktop/Sources/*.swift; do
  [[ "$file_name" == desktop/Sources/Main.swift ]] || sources+=("$file_name")
done
swiftc -D OUTPACE_JOURNEY -j 4 -swift-version 5 -parse-as-library "${sources[@]}" \
  desktop/tests/GoalJourney.swift "$work/Entry.swift" -o "$app/Contents/MacOS/McCAD"
codesign --force --sign - --timestamp=none "$app"
export MCCAD_OUT="$dest/workspace" MCCAD_STUDIO_DIR="$dest/studies"
mkdir -p "$MCCAD_OUT" "$MCCAD_STUDIO_DIR"
"$app/Contents/MacOS/McCAD" --test-goal-journey "$dest/frames" "$file" "$repo/desktop/tests/goal-journey.js"
python3 desktop/tests/goal_movie.py "$dest" "$dest/Outpace-Goal-Based-Design.mp4"
