# Sourced by notarize-mac.sh. Match the account running the release, even
# when more than one Mac user is logged in. Unknown status means don't wait.
notary_session_locked() {
    local sessions i=0 uid locked
    sessions=$(/usr/sbin/ioreg -n Root -d1 -a | /usr/bin/plutil -extract IOConsoleUsers xml1 -o - -) || return 1
    while uid=$(/usr/bin/plutil -extract "$i.kCGSSessionUserIDKey" raw -o - - 2>/dev/null <<<"$sessions"); do
        if [[ $uid == "$UID" ]]; then
            locked=$(/usr/bin/plutil -extract "$i.CGSSessionScreenIsLocked" raw -o - - 2>/dev/null <<<"$sessions") || return 1
            [[ $locked == true ]]
            return
        fi
        i=$((i + 1))
    done
    return 1
}

# notarytool can report a missing profile for errSecInteractionNotAllowed
# (-25308). Retry only this local lookup failure with a confirmed locked
# session and no response. Never replay an ambiguous submission.
run_notary() {
    local op=$1 status deadline remaining
    local reply="$staging/notary.stdout" error="$staging/notary.stderr"
    deadline=$((SECONDS + unlock_timeout))
    while true; do
        if "${notary[@]}" "$@" >"$reply" 2>"$error"; then
            cat "$error" >&2
            cat "$reply"
            return 0
        else
            status=$?
        fi
        if [[ $status != 69 || -s $reply ]] ||
           ! /usr/bin/grep -q '^Error: No Keychain password item found for profile:' "$error" ||
           /usr/bin/grep -Evq "^($|Error: No Keychain password item found for profile:.*|Run 'notarytool store-credentials'.*)$" "$error" ||
           ! notary_session_locked; then
            cat "$error" >&2
            cat "$reply"
            return "$status"
        fi
        printf 'Mac is locked. Unlock it to resume notarization (%s) with the saved Keychain profile.\n' "$op" >&2
        while notary_session_locked; do
            remaining=$((deadline - SECONDS))
            if (( remaining <= 0 )); then
                printf 'Unlock wait ended. Rerun the same command after unlock. No credentials were changed.\n' >&2
                return "$status"
            fi
            sleep "$((remaining < 10 ? remaining : 10))"
        done
        printf 'Mac unlocked. Retrying notarytool %s.\n' "$op" >&2
    done
}
