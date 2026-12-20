#!/bin/bash
set -euo pipefail

if [[ -z "${MCCAD_MAC_NOTARY_PROFILE:-}" || ( $# != 2 && "${1:-}" != --check ) ]]; then
    printf 'Set MCCAD_MAC_NOTARY_PROFILE and pass --check or the signed Outpace.app and its release directory.\n' >&2
    exit 2
fi
unlock_timeout=${MCCAD_MAC_NOTARY_UNLOCK_TIMEOUT:-43200}
if ! [[ $unlock_timeout =~ ^(0|[1-9][0-9]{0,5})$ ]]; then
    printf 'Use 0 to 999999 seconds for MCCAD_MAC_NOTARY_UNLOCK_TIMEOUT.\n' >&2
    exit 2
fi
source "$(dirname "$0")/notary-keychain.sh"
notary=(/usr/bin/xcrun notarytool)
auth=(--keychain-profile "$MCCAD_MAC_NOTARY_PROFILE" --output-format json)
if [[ $1 == --check ]]; then
    [[ $# == 1 ]] || exit 2
    staging=$(mktemp -d)
    trap 'rm -rf "$staging"' EXIT
    run_notary history "${auth[@]}" >/dev/null
    printf 'Apple accepted the saved Keychain profile.\n'
    exit 0
fi
app=$1
out=$2
mkdir -p "$out"
out=$(cd "$out" && pwd)
staging=$(mktemp -d "$out/.notary.XXXXXXXX")
trap 'rm -rf "$staging"' EXIT

/usr/bin/codesign --verify --deep --strict "$app"
/usr/bin/codesign -d --verbose=4 "$app" 2> "$staging/signature.txt"
if ! /usr/bin/grep -q '^Authority=Developer ID Application:' "$staging/signature.txt" ||
   ! /usr/bin/grep -q '^CodeDirectory .*runtime' "$staging/signature.txt"; then
    printf 'The app needs an Apple Developer ID Application signature and hardened runtime.\n' >&2
    exit 1
fi
/usr/bin/grep '^CDHash=' "$staging/signature.txt" > "$staging/cdhash.txt"

if [[ -f "$out/submission.json" ]]; then
    if ! cmp -s "$staging/cdhash.txt" "$out/cdhash.txt"; then
        printf 'This directory records a different app signature. Choose a new release output directory.\n' >&2
        exit 1
    fi
else
    # If the Mac is locked, check access before spending time on a large ZIP.
    if notary_session_locked; then
        run_notary history "${auth[@]}" >/dev/null
    fi
    /usr/bin/ditto -c -k --sequesterRsrc --keepParent "$app" "$staging/submission.zip"
    run_notary submit "$staging/submission.zip" "${auth[@]}" > "$staging/submission.json"
    mv "$staging/cdhash.txt" "$out/cdhash.txt"
    mv "$staging/submission.json" "$out/submission.json"
    rm "$staging/submission.zip"
fi
submission=$(/usr/bin/plutil -extract id raw -o - "$out/submission.json")
printf 'Apple submission %s\n' "$submission"
run_notary wait "$submission" "${auth[@]}" --timeout 20m > "$staging/decision.json"
mv "$staging/decision.json" "$out/decision.json"
decision=$(/usr/bin/plutil -extract status raw -o - "$out/decision.json")
if [[ "$decision" != Accepted ]]; then
    run_notary log "$submission" "$out/apple-report.json" --keychain-profile "$MCCAD_MAC_NOTARY_PROFILE"
    printf 'Apple status %s. See %s/apple-report.json.\n' "$decision" "$out" >&2
    exit 1
fi

/usr/bin/xcrun stapler staple "$app"
/usr/bin/xcrun stapler validate "$app"
/usr/sbin/spctl --assess --type execute --verbose=4 "$app"
/usr/bin/ditto -c -k --sequesterRsrc --keepParent "$app" "$staging/Outpace.zip"
/usr/bin/ditto -x -k "$staging/Outpace.zip" "$staging/extracted"
extracted="$staging/extracted/$(basename "$app")"
/usr/bin/codesign --verify --deep --strict "$extracted"
/usr/bin/xcrun stapler validate "$extracted"
/usr/sbin/spctl --assess --type execute --verbose=4 "$extracted"
(cd "$staging" && /usr/bin/shasum -a 256 Outpace.zip > Outpace.zip.sha256)
mv "$staging/Outpace.zip" "$staging/Outpace.zip.sha256" "$out/"
printf '%s/Outpace.zip\n' "$out"
