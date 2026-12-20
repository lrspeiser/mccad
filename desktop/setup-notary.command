#!/bin/bash
# Only Apple's secure prompt handles the app-specific password.
set +x
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
unset MCCAD_MAC_NOTARY_PROFILE MCCAD_MAC_NOTARY_KEYCHAIN
export MCCAD_MAC_NOTARY_UNLOCK_TIMEOUT=0
here=$(cd "$(dirname "$0")" && pwd)
source "$here/notary-keychain.sh"
configure_notary

verify() {
    /bin/bash "$here/notarize-mac.sh" --check
}

setup() {
    if [[ ! -t 0 || ! -t 1 ]] || notary_session_locked; then
        echo "Open this setup in Terminal on your unlocked Mac." >&2
        return 2
    fi
    local app=/Applications/Outpace.app team account diagnostic
    if ! /usr/bin/codesign --verify --strict -R='identifier "com.mccad.desktop" and anchor apple generic and certificate leaf[field.1.2.840.113635.100.6.1.13] exists' "$app"; then
        echo "Could not verify the installed Outpace developer signature." >&2
        return 1
    fi
    team=$(/usr/bin/codesign -dv --verbose=4 "$app" 2>&1 | sed -n 's/^TeamIdentifier=//p')
    [[ $team =~ ^[A-Z0-9]{10}$ ]] || { echo "Unable to identify the Apple team." >&2; return 1; }
    echo "Outpace notarization • Developer team $team"
    if diagnostic=$(verify 2>&1); then
        echo "Your Outpace profile already works. Keeping it."
        return
    fi
    if [[ $diagnostic != *"Cannot read profile $notary_profile in the selected file keychain."* ]]; then
        printf '%s\n' "$diagnostic" >&2
        echo "Apple access failed. Existing credentials have been left alone." >&2
        return 1
    fi
    echo "This saves or replaces only $notary_profile in your Mac login Keychain."
    echo "It can be used while the screen is locked and the login Keychain is open."
    echo "At https://account.apple.com choose Sign-In and Security → App-Specific Passwords."
    echo "Create one named Outpace Notarization. Use it only at Apple's hidden password prompt."
    read -r -p "Developer Apple Account email (Return to cancel): " account
    [[ -n $account ]] || exit 0
    [[ $account == *@* && $account != -* && $account != *[[:space:]]* ]] || {
        echo "Enter your developer account email at this prompt." >&2
        return 2
    }
    /usr/bin/xcrun notarytool store-credentials "$notary_profile" --validate \
        --apple-id "$account" --team-id "$team" --keychain "$notary_keychain"
    verify
}

record_check() {
    local dir="$HOME/Library/Application Support/Outpace/Release" temp
    mkdir -p "$dir"
    temp=$(mktemp "$dir/.test.XXXXXXXX")
    printf '%s  %s\n' "$(date -u '+%Y-%m-%d %H:%M:%S UTC')" "$1" >"$temp"
    mv "$temp" "$dir/locked-check.txt"
    printf '%s\n' "$1"
}

check_locked() {
    local deadline=$((SECONDS + 180))
    record_check "Waiting up to three minutes for screen lock."
    echo "Press Control-Command-Q now. Leave the Mac locked for 20 seconds."
    echo "This checks Apple access without uploading any files. Unlock normally to see the result."
    until notary_session_locked; do
        if ((SECONDS >= deadline)); then
            record_check "Screen lock was not observed. Run setup again to repeat the check."
            return 2
        fi
        sleep 2
    done
    sleep 5
    if ! notary_session_locked; then
        record_check "Unlocked too soon to confirm. Run setup again to repeat the check."
        return 2
    fi
    if ! verify; then
        record_check "Apple access could not be verified while locked. Check the Terminal error."
        return 1
    fi
    if ! notary_session_locked; then
        record_check "Apple accepted the profile but the screen unlocked during the test. Repeat to confirm."
        return 2
    fi
    record_check "Success. Apple accepted the Outpace profile while the screen was locked."
}

case ${1:-} in
    '') setup; check_locked ;;
    --check-locked) check_locked ;;
    *) echo "Usage: setup-notary.command [--check-locked]" >&2; exit 2 ;;
esac
