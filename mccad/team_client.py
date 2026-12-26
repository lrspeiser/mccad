"""Expose the authenticated team service through the local MCP transport."""

import base64
import hashlib
import json
import os
import ssl
import stat
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import httpx
from mcp.server.fastmcp import FastMCP

from .api import outputs
from .http import COMMANDS
from .revisions import Read
from .team import CREDENTIAL
from .team_transport import REDEEM, SESSION, TOOLS

MAX_CHECKOUT = 32 * 1024 * 1024


def private_token(path, prefix):
    with path.open() as file:
        info = os.fstat(file.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size > 256
            or info.st_mode & 0o077
            or info.st_uid != os.getuid()
        ):
            raise ValueError("Use an owner-only credential file")
        token = file.read(256).strip()
    if not token.startswith(prefix) or not CREDENTIAL.fullmatch(token):
        raise ValueError("Invalid team credential file")
    return token


def config():
    url = os.getenv("MCCAD_TEAM_URL", "http://127.0.0.1:8765")
    parts = urlsplit(url)
    local = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not parts.hostname
        or parts.path not in {"", "/"}
        or parts.query
        or parts.fragment
        or parts.username is not None
        or parts.password is not None
        or not (parts.scheme == "https" or parts.scheme == "http" and local)
    ):
        raise ValueError("Use an HTTPS team origin or loopback HTTP")
    file = os.getenv("MCCAD_TEAM_TOKEN_FILE")
    if not file:
        raise ValueError("Set MCCAD_TEAM_TOKEN_FILE to an owner-only credential file")
    ca = os.getenv("MCCAD_TEAM_CA_FILE")
    return (
        url.rstrip("/"),
        Path(file).expanduser(),
        ssl.create_default_context(cafile=ca) if ca else True,
    )


def connection(url, verify, token):
    return httpx.Client(
        base_url=url,
        headers={"Authorization": "Bearer " + token},
        verify=verify,
        trust_env=False,
        follow_redirects=False,
        timeout=httpx.Timeout(300, connect=10),
    )


def post(client, route, data):
    result = client.post(route, json=data)
    if result.status_code >= 400:
        description = result.json().get("error", "")
        raise RuntimeError(
            f"Team service returned HTTP {result.status_code}. {str(description)[:400]}"
        )
    if result.status_code != 200:
        raise RuntimeError(f"Unexpected team service response {result.status_code}")
    return result.json()


def redeem_invitation(url, destination, verify, invitation):
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with (
            os.fdopen(fd, "w", encoding="ascii") as target,
            connection(url, verify, invitation) as client,
        ):
            result = post(client, REDEEM, {})
            token = result.pop("token")
            if not token.startswith("mca_") or not CREDENTIAL.fullmatch(token):
                raise ValueError("Server returned an invalid credential")
            target.write(token + "\n")
            target.flush()
            os.fsync(target.fileno())
    except (OSError, ValueError, RuntimeError, httpx.HTTPError):
        destination.unlink(missing_ok=True)
        raise
    return result


def offline_checkout(client, request):
    manifest = post(client, "/v2/projects/bundle", request.model_dump(mode="json"))
    if manifest["project"] != request.project or request.revision not in {
        None,
        manifest["revision"],
    }:
        raise ValueError("The archive does not match the requested revision")
    directory = outputs() / "team-downloads"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    expected = manifest["sha256"]["project.mccad"]
    destination = directory / f"{request.project}-{manifest['revision']}.mccad"
    checksum = hashlib.sha256()
    offset = 0
    with NamedTemporaryFile(dir=directory, delete=False) as output:
        staging = Path(output.name)
        try:
            while offset is not None:
                chunk = post(
                    client,
                    "/v2/artifact",
                    {
                        "handle": manifest["handle"],
                        "name": "project.mccad",
                        "offset": offset,
                        "limit": 65536,
                    },
                )
                block = base64.b64decode(chunk["base64"], validate=True)
                end = offset + len(block)
                if (
                    not block
                    or chunk["offset"] != offset
                    or chunk["sha256"] != expected
                    or not (
                        end <= chunk["size"] == manifest["size"] <= MAX_CHECKOUT
                        and chunk["next_offset"] == (end if end < chunk["size"] else None)
                    )
                ):
                    raise ValueError("The portable checkout does not match the signed artifact")
                checksum.update(block)
                output.write(block)
                offset = chunk["next_offset"]
            if checksum.hexdigest() != expected:
                raise ValueError("The portable checkout checksum changed")
            output.close()
            staging.replace(destination)
        finally:
            staging.unlink(missing_ok=True)
    return {
        "project": request.project,
        "revision": manifest["revision"],
        "sha256": expected,
        "file": str(destination),
    }


def build_server(client):
    identity = post(client, SESSION, {})
    server = FastMCP("mccad-team")

    def add(name, route):
        schema, action = COMMANDS[route]

        def relay(request) -> dict[str, object]:
            return post(client, route, request.model_dump(mode="json"))

        relay.__annotations__["request"] = schema
        server.add_tool(
            relay,
            name=name,
            description=action.__doc__ or f"Run {name} in the shared Outpace project.",
        )

    for name, route in TOOLS[identity["role"]].items():
        add(name, route)

    @server.tool()
    def team_checkout(request: Read) -> dict[str, object]:
        """Download a verified portable copy of a shared revision to open offline in Outpace."""
        return offline_checkout(client, request)

    return server


def main():
    url, destination, verify = config()
    if sys.argv[1:] == ["--redeem"]:
        invitation = private_token(Path(os.environ["MCCAD_TEAM_INVITE_FILE"]).expanduser(), "mci_")
        print(json.dumps(redeem_invitation(url, destination, verify, invitation)))
        return
    if sys.argv[1:]:
        raise ValueError("Unknown team MCP client argument")
    with connection(url, verify, private_token(destination, "mca_")) as client:
        build_server(client).run()


if __name__ == "__main__":
    main()
