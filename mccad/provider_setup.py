"""Local setup for official Mac clients. Never read, copy or return credentials."""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

import httpx


@dataclass(frozen=True)
class Client:
    program: str
    version: str
    url: str
    digest: str
    requirement: str
    member: str | None
    login: tuple[str, ...]
    status: tuple[str, ...]


# Pin both the vendor's release digest and its Developer ID. No install scripts,
# shell profile edits or replacement of a user's existing CLI.
CLIENTS = {
    "codex": Client(
        "codex",
        "0.180.0",
        "https://github.com/openai/codex/releases/download/rust-v0.180.0/codex-package-aarch64-apple-darwin.tar.gz",
        "5f97f7d00c22de7823bfd2da5561a0f76c444749b7b0917fd6ffaa33831934b1",
        'identifier "codex" and certificate leaf[subject.OU] = "2DC432GLL2"',
        "bin/codex",
        ("login",),
        ("login", "status"),
    ),
    "claude": Client(
        "claude",
        "2.1.357",
        "https://downloads.claude.ai/claude-code-releases/2.1.357/darwin-arm64/claude",
        "c48f67bce7a56f3ee13922cb03cc0e5eaf5ced60bd23b4b367d9c77e6dc9d091",
        'identifier "com.anthropic.claude-code" and certificate leaf[subject.OU] = "Q6L2SF6YDW"',
        None,
        ("auth", "login", "--claudeai"),
        ("auth", "status", "--json"),
    ),
    "gemini": Client(
        "agy",
        "1.6.3",
        "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.6.3-6436761342181376/darwin-arm/cli_mac_arm64.tar.gz",
        "715a299e17b68ae6231e33f5759cc96d8f96294bee14b2774d62559e42a97e65cb9663bf8aeb79f50aaadf0277fc1a013a750a180f8fbe42e607bcf22f65e78d",
        'identifier "cli" and certificate leaf[subject.OU] = "EQHXZ8M8AV"',
        "antigravity",
        ("login",),
        ("login", "--status"),
    ),
}


def managed(client):
    return (
        Path.home()
        / "Library/Application Support/McCAD/Clients"
        / client.program
        / client.version
        / client.program
    )


def signature(file, client):
    rule = "anchor apple generic and " + client.requirement
    subprocess.run(
        ["/usr/bin/codesign", "--verify", "--strict", "-R=" + rule, file],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=30,
    )


def components(client):
    # The standalone Codex archive passes login checks but lacks the host
    # needed for tool execution. Install its signed siblings before the CLI.
    if client.program == "codex":
        for name in ("codex-code-mode-host", "codex-exec-server"):
            yield replace(
                client,
                program=name,
                member="bin/" + name,
                requirement=client.requirement.replace('"codex"', f'"{name}"'),
            )
    yield client


def find(provider):
    spec = CLIENTS[provider]
    explicit = os.getenv("OUTPACE_CLI_" + provider.upper())
    if (
        explicit
        and Path(explicit).name == spec.program
        and Path(explicit).is_file()
        and os.access(explicit, os.X_OK)
    ):
        return Path(explicit)
    binary = managed(spec)
    if binary.is_file() and not binary.is_symlink():
        for component in components(spec):
            file = binary.with_name(component.program)
            if file.is_symlink() or not file.is_file():
                return None
            signature(file, component)
        return binary
    try:
        if provider == "codex":
            from .codex_chat import codex_binary

            return Path(codex_binary())
        from .client_chat import locate

        return Path(locate(provider))
    except ValueError:
        return None


def fetch(client, archive):
    h = hashlib.sha512() if len(client.digest) == 128 else hashlib.sha256()
    with httpx.stream("GET", client.url, follow_redirects=True, timeout=45) as response:
        response.raise_for_status()
        if response.url.scheme != "https":
            raise ValueError("Unexpected download address.")
        with archive.open("xb") as stream:
            for chunk in response.iter_bytes(1024 * 512):
                if stream.tell() + len(chunk) > 550_000_000:
                    raise ValueError("Unexpected download size.")
                stream.write(chunk)
                h.update(chunk)
    if h.hexdigest() != client.digest:
        raise ValueError("The downloaded client did not match the release.")


def install(client):
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise ValueError("Automatic install requires an Apple silicon Mac.")
    target = managed(client)
    target.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        archive = Path(folder) / "download"
        fetch(client, archive)
        files = list(components(client))
        if client.member:
            with tarfile.open(archive, "r:gz") as package:
                for item in files:
                    entry = package.getmember(item.member)
                    if not entry.isfile() or entry.size > 650_000_000:
                        raise ValueError("Invalid application archive.")
                    binary = Path(folder) / item.program
                    with package.extractfile(entry) as data, binary.open("xb") as out:
                        shutil.copyfileobj(data, out)
        else:
            archive.rename(Path(folder) / client.program)
        for item in files:
            binary = Path(folder) / item.program
            binary.chmod(0o700)
            signature(binary, item)
        for item in files:
            (Path(folder) / item.program).replace(target.with_name(item.program))
    return target


def client_env(binary):
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "MCCAD_", "CLAUDECODE"))
    }
    env["PATH"] = str(Path(binary).parent) + os.pathsep + env.get("PATH", "")
    return env


def account(provider, binary):
    """Only a one-way account binding can be retained alongside a provider thread."""
    p = subprocess.run(
        [binary, *CLIENTS[provider].status],
        env=client_env(binary),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=18,
        check=False,
        cwd=Path.home(),
    )
    msg = (p.stdout + p.stderr).decode(errors="replace")
    if provider == "codex":
        if p.returncode == 0 and "Logged in using ChatGPT" in msg:
            return "ready", None
        if p.returncode == 0:
            return "api", None
        return "signedOut", None
    if p.returncode:
        return ("unknown" if "unknown flag" in msg.lower() else "signedOut"), None
    identity = None
    if provider == "claude":
        obj = json.loads(p.stdout)
        if not obj.get("loggedIn"):
            return "signedOut", None
        if obj.get("email"):
            identity = str(obj["email"]) + "|" + str(obj.get("orgId", ""))
    elif email := re.search(r"[^\s<>]+@[^\s<>]+", msg):
        identity = email[0]
    return "ready", hashlib.sha256(
        (provider + "|" + identity).encode()
    ).hexdigest() if identity else None


def inspect_client(provider, install_missing=False):
    binary = install(CLIENTS[provider]) if install_missing else find(provider)
    if not binary:
        return {"state": "missing"}
    try:
        state = account(provider, binary)[0]
    except (OSError, subprocess.SubprocessError, ValueError):
        state = "unknown"
    return {"state": state, "path": str(binary)}


def main():
    action, provider = sys.argv[1:]
    if provider not in CLIENTS or action not in ("status", "install", "login"):
        raise SystemExit(2)
    try:
        if action == "login":
            binary = find(provider)
            if not binary:
                raise SystemExit(2)
            os.chdir(Path.home())
            os.execve(binary, [str(binary), *CLIENTS[provider].login], client_env(binary))
        print(json.dumps(inspect_client(provider, action == "install")))
    except (
        OSError,
        ValueError,
        subprocess.SubprocessError,
        httpx.HTTPError,
        tarfile.TarError,
        KeyError,
    ):
        print(json.dumps({"state": "failed"}))


if __name__ == "__main__":
    main()
