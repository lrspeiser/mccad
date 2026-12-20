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
