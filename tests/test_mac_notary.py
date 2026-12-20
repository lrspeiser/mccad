"""Exercise the release shell with a fake client. No Keychain or Apple access."""

import os
import subprocess
from pathlib import Path

import pytest

DESKTOP = Path(__file__).resolve().parents[1] / "desktop"

HARNESS = r"""
set -euo pipefail
source "$1/notary-keychain.sh"
staging=$PWD
unlock_timeout=$2
op=$3
scenario=$4
locked=1
attempt=0
notary_session_locked() { [[ $locked == 1 ]]; }
sleep() { locked=0; }
fake_client() {
    [[ $1 == "$op" && $2 == --keychain-profile && $3 == test ]]
    attempt=$((attempt+1))
    echo "$1" >> attempts
    if [[ $attempt == 1 && $scenario != accessible ]]; then
        case "$scenario" in
            missing) locked=0 ;;
            network) echo "network failure" >&2; return 69 ;;
            invalid) echo "HTTP 401" >&2; return 1 ;;
            partial) echo '{"id":"existing"}' ;;
            ambiguous) echo "upload started" >&2 ;;
        esac
        echo "Error: No Keychain password item found for profile: test" >&2
        echo >&2
        echo "Run 'notarytool store-credentials' to create another credential profile." >&2
        return 69
    fi
    echo '{"id":"success"}'
}
notary=(fake_client)
run_notary "$op" --keychain-profile test
"""


def invoke(folder, op, scenario, timeout=60):
    result = subprocess.run(
        ["/bin/bash", "-c", HARNESS, "test", DESKTOP, str(timeout), op, scenario],
        check=False,
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=5,
    )
    return result, (folder / "attempts").read_text().splitlines()


@pytest.mark.parametrize("op", ["history", "submit", "wait", "log"])
def test_resume_once_after_unlock(tmp_path, op):
    result, calls = invoke(tmp_path, op, "locked")
    assert result.returncode == 0
    assert calls == [op, op]
    assert result.stdout.strip() == '{"id":"success"}'
    assert "Mac is locked" in result.stderr and "store-credentials" not in result.stderr


@pytest.mark.parametrize(
    "scenario,code",
    [
        ("accessible", 0),
        ("network", 69),
        ("missing", 69),
        ("invalid", 1),
        ("partial", 69),
        ("ambiguous", 69),
    ],
)
def test_no_replay(tmp_path, scenario, code):
    result, calls = invoke(tmp_path, "submit", scenario)
    assert result.returncode == code
    assert calls == ["submit"]
    assert "Mac is locked" not in result.stderr
    if scenario == "missing":
        assert "No Keychain password item" in result.stderr


def test_noninteractive_locked_check(tmp_path):
    result, calls = invoke(tmp_path, "history", "locked", timeout=0)
    assert result.returncode == 69 and calls == ["history"]
    assert "Rerun the same command" in result.stderr and "store-credentials" not in result.stderr


def test_reject_invalid_timeout_before_apple_contact(tmp_path):
    result = subprocess.run(
        ["/bin/bash", DESKTOP / "notarize-mac.sh", "--check"],
        check=False,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "MCCAD_MAC_NOTARY_PROFILE": "test",
            "MCCAD_MAC_NOTARY_UNLOCK_TIMEOUT": "-1",
        },
    )
    assert result.returncode == 2 and "seconds" in result.stderr


def local_setup(tmp_path):
    """Run copies against local stand-ins, never against a real Apple account."""
    home = tmp_path / "test home"
    keychain = home / "Library/Keychains/login.keychain-db"
    keychain.parent.mkdir(parents=True)
    keychain.touch()
    helper = (DESKTOP / "notary-keychain.sh").read_text()
    (home / "notary-keychain.sh").write_text(
        helper
        + """
notary_session_locked() { [[ -f $HOME/locked ]]; }
sleep() { touch "$HOME/locked"; }
"""
    )
    for name in ("notarize-mac.sh", "setup-notary.command"):
        source = (DESKTOP / name).read_text()
        source = source.replace("/usr/bin/xcrun", '/bin/bash "$HOME/client"')
        source = source.replace("/usr/bin/codesign", '/bin/bash "$HOME/sign"')
        source = source.replace("! -t 0 || ! -t 1", "0 == 1")
        (home / name).write_text(source)
    (home / "sign").write_text("echo TeamIdentifier=TESTTEAM01 >&2\n")
    (home / "client").write_text(
        r"""
set -eu
printf '%s\n' "$*" >> "$HOME/calls"
case "$2" in
    store-credentials)
        [[ $3 == Outpace-Notary && $4 == --validate && $5 == --apple-id &&
           $6 == person@example.org && $7 == --team-id && $8 == TESTTEAM01 &&
           $9 == --keychain && ${10} == "$HOME/Library/Keychains/login.keychain-db" && $# == 10 ]]
        touch "$HOME/saved" ;;
    history)
        if [[ -e $HOME/offline ]]; then echo 'Network unavailable' >&2; exit 69; fi
        if [[ ! -e $HOME/saved ]]; then
            echo 'Error: No Keychain password item found for profile: Outpace-Notary' >&2
            exit 69
        fi
        [[ ! -e $HOME/drop_lock ]] || unlink "$HOME/locked"
        echo private-history ;;
    *) exit 99 ;;
esac
"""
    )
    return home


def run_copy(home, script, *args, **env):
    return subprocess.run(
        ["/bin/bash", home / script, *args],
        check=False,
        cwd=home,
        capture_output=True,
        text=True,
        input="person@example.org\n",
        timeout=5,
        env={"HOME": str(home), "PATH": "/bin:/usr/bin", **env},
    )


def test_setup_uses_apple_prompt_and_checks_same_profile_while_locked(tmp_path):
    home = local_setup(tmp_path)
    result = run_copy(
        home,
        "setup-notary.command",
        MCCAD_MAC_NOTARY_PROFILE="old",
        MCCAD_MAC_NOTARY_KEYCHAIN="/wrong/path",
    )
    assert result.returncode == 0, result.stderr
    assert "Success." in result.stdout and "private-history" not in result.stdout
    calls = (home / "calls").read_text().splitlines()
    assert [line.split()[1] for line in calls] == [
        "history",
        "store-credentials",
        "history",
        "history",
    ]
    assert all("Outpace-Notary" in line and "--keychain " in line for line in calls)
    assert not any("--password" in line or "--sync" in line for line in calls)
    report = (home / "Library/Application Support/Outpace/Release/locked-check.txt").read_text()
    assert "Success." in report and "person" not in report and "private-history" not in report


def test_existing_setup_does_not_overwrite_or_claim_success_after_unlock(tmp_path):
    home = local_setup(tmp_path)
    (home / "saved").touch()
    (home / "locked").touch()
    (home / "drop_lock").touch()
    result = run_copy(home, "setup-notary.command", "--check-locked")
    assert result.returncode == 2 and "unlocked during the test" in result.stdout
    (home / "drop_lock").unlink()
    result = run_copy(home, "setup-notary.command")
    assert result.returncode == 0 and "already works" in result.stdout
    assert "store-credentials" not in (home / "calls").read_text()


def test_missing_dedicated_profile_never_falls_back(tmp_path):
    home = local_setup(tmp_path)
    (home / "locked").touch()
    result = run_copy(home, "notarize-mac.sh", "--check")
    assert result.returncode == 69 and "file keychain" in result.stderr
    calls = (home / "calls").read_text().splitlines()
    assert len(calls) == 1 and "--keychain-profile Outpace-Notary --keychain " in calls[0]


def test_setup_preserves_profile_on_network_error(tmp_path):
    home = local_setup(tmp_path)
    (home / "offline").touch()
    result = run_copy(home, "setup-notary.command")
    assert result.returncode == 1 and "Network unavailable" in result.stderr
    assert "store-credentials" not in (home / "calls").read_text()


def test_custom_profile_keeps_its_own_store(tmp_path):
    home = local_setup(tmp_path)
    (home / "saved").touch()
    result = run_copy(home, "notarize-mac.sh", "--check", MCCAD_MAC_NOTARY_PROFILE="other")
    assert result.returncode == 0
    assert "--keychain " not in (home / "calls").read_text()
    result = run_copy(
        home,
        "notarize-mac.sh",
        "--check",
        MCCAD_MAC_NOTARY_PROFILE="other",
        MCCAD_MAC_NOTARY_KEYCHAIN="/missing",
    )
    assert result.returncode == 2 and "absolute path" in result.stderr
    assert len((home / "calls").read_text().splitlines()) == 1
