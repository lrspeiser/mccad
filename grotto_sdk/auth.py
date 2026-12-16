"""Use the real GitHub CLI browser flow. No OAuth client secret in desktop apps."""

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from .crypto import save

VERIFY = "https://github.com/login/device"
HELPER = Path(__file__).resolve().parents[1] / "bin" / "gh"


def executable():
    for path in (
        HELPER,
        Path("/opt/homebrew/bin/gh"),
        Path("/usr/local/bin/gh"),
        shutil.which("gh"),
    ):
        if path and Path(path).is_file():
            return str(path)
    raise ValueError("The GitHub sign-in helper is missing. Install the complete application.")


def environment(config=None):
    env = {
        "HOME": str(Path.home()),
        "PATH": "/usr/bin:/bin",
        "GH_PROMPT_DISABLED": "1",
        "GH_NO_UPDATE_NOTIFIER": "1",
        "GH_BROWSER": "/usr/bin/true",
        "NO_COLOR": "1",
    }
    if config:
        env["GH_CONFIG_DIR"] = str(config)
    return env


def read(folder):
    path = folder / "session.json"
    return json.loads(path.read_bytes()) if path.is_file() else {}


def status(folder):
    data = read(folder)
    if data.get("state") in ("starting", "pending") and time.time() >= data["expires"]:
        return {"state": "expired"}
    return {
        k: v
        for k, v in data.items()
        if k in ("state", "code", "url", "expires", "login", "id", "message", "capabilities")
    } or {"state": "signed_out"}


def credential(folder, legacy=False):
    info = read(folder)
    if info.get("state") == "signed_in":
        config = folder / info["attempt"] if info["attempt"] != "existing" else None
    elif legacy and not info:
        config = None
    else:
        raise ValueError("Sign in with GitHub in the sharing panel first.")
    result = subprocess.run(
        [executable(), "auth", "token", "--hostname", "github.com"],
        capture_output=True,
        env=environment(config),
        stdin=subprocess.DEVNULL,
        timeout=15,
        check=False,
    )
    if result.returncode or not result.stdout.strip():
        raise ValueError("GitHub access is unavailable. Sign in again.")
    return result.stdout.decode().strip()


def account(folder, attempt):
    config = folder / attempt if attempt != "existing" else None
    if config is not None:
        hosts = config / "hosts.yml"
        if not hosts.is_file() or b"oauth_token:" in hosts.read_bytes():
            hosts.unlink(missing_ok=True)
            raise ValueError("Unlock your Mac keychain and sign in again.")
    proc = subprocess.run(
        [executable(), "api", "user", "--hostname", "github.com", "--jq", "[.login,.id]"],
        check=False,
        env=environment(config),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
    )
    if proc.returncode:
        raise ValueError("Could not verify this GitHub sign-in.")
    login, uid = json.loads(proc.stdout)
    if not isinstance(uid, int) or not isinstance(login, str):
        raise TypeError("Invalid GitHub identity")
    return {
        "state": "signed_in",
        "login": login,
        "id": uid,
        "attempt": attempt,
        "capabilities": ["project-sharing"],
    }


def update(folder, info, attempt=None):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (folder / "lock").open("ab") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        if attempt and read(folder).get("attempt") != attempt:
            return False
        save(folder / "session.json", info)
    return True


def sign_out(folder):
    # Remove the app's binding. Never revoke credentials used by an unrelated CLI session.
    old = read(folder).get("attempt", "")
    update(folder, {"state": "signed_out"})
    if re.fullmatch("[0-9a-f]{32}", old):
        (folder / old / "hosts.yml").unlink(missing_ok=True)
    return status(folder)


def begin(folder, existing=False):
    if existing:
        update(folder, account(folder, "existing"))
        return status(folder)
    if status(folder)["state"] in ("starting", "pending"):
        return status(folder)
    executable()
    attempt = uuid.uuid4().hex
    update(folder, {"state": "starting", "attempt": attempt, "expires": time.time() + 45})
    env = environment()
    for key in (
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONNOUSERSITE",
        "PYTHONSAFEPATH",
        "PYTHONDONTWRITEBYTECODE",
    ):
        if key in os.environ:
            env[key] = os.environ[key]
    subprocess.Popen(
        [sys.executable, "-P", "-m", "grotto_sdk.auth", str(folder), attempt],
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return status(folder)


def login(folder, attempt):
    import selectors

    config = folder / attempt
    config.mkdir(mode=0o700)
    process = None
    keep = False
    try:
        if read(folder).get("attempt") != attempt:
            return
        process = subprocess.Popen(
            [
                executable(),
                "auth",
                "login",
                "--hostname",
                "github.com",
                "--web",
                "--clipboard=false",
                "--git-protocol",
                "https",
                "--skip-ssh-key",
            ],
            env=environment(config),
            cwd=config,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            output = b""
            shown = False
            while process.poll() is None:
                current = read(folder)
                if current.get("attempt") != attempt or time.time() > current["expires"]:
                    return
                if selector.select(1):
                    data = os.read(process.stdout.fileno(), 4096)
                    if not data:
                        break
                    if not shown:
                        output = (output + data)[-8192:]
                        match = re.search(rb"\b([A-Z0-9]{4}-[A-Z0-9]{4})\b", output)
                        if match:
                            shown = update(
                                folder,
                                {
                                    "state": "pending",
                                    "url": VERIFY,
                                    "code": match[1].decode(),
                                    "attempt": attempt,
                                    "expires": time.time() + 870,
                                },
                                attempt,
                            )
            if process.wait(timeout=6):
                raise ValueError("GitHub sign-in did not complete.")
        keep = update(folder, account(folder, attempt), attempt)
    except (OSError, TypeError, ValueError, subprocess.SubprocessError):
        update(
            folder,
            {
                "state": "failed",
                "message": "GitHub sign-in failed. Check your connection and unlock the keychain, then retry.",
            },
            attempt,
        )
    finally:
        if process and process.poll() is None:
            process.kill()
            process.wait()
        if not keep:
            (config / "hosts.yml").unlink(missing_ok=True)


if __name__ == "__main__":
    login(Path(sys.argv[1]), sys.argv[2])
