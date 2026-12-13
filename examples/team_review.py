"""Run a TLS review of one real fixture through independent MCP clients."""

import argparse
import asyncio
import hashlib
import json
import os
import socket
import ssl
import subprocess
import sys
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

import cadquery as cq
import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from examples.project_transfer import PROJECT, fixture, intent, width, workspace
from mccad.team import administrative_actor
from mccad.team_client import connection, post, redeem_invitation
from mccad.team_transport import SESSION


@contextmanager
def host(out, actor):
    tls = out / "tls"
    tls.mkdir(mode=0o700)
    cert, key = tls / "fixture-ca.pem", tls / "fixture-key.pem"
    conf = tls / "fixture.conf"
    conf.write_text(
        "[req]\ndistinguished_name=dn\nx509_extensions=extensions\nprompt=no\n"
        "[dn]\nCN=mccad-local-test\n[extensions]\nsubjectAltName=IP:127.0.0.1\n"
    )
    subprocess.run(
        [
            "openssl",
            "req",
            "-new",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-days",
            "1",
            "-config",
            str(conf),
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        capture_output=True,
        check=True,
    )
    key.chmod(0o600)
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    url = f"https://127.0.0.1:{port}"
    verify = ssl.create_default_context(cafile=str(cert))
    with (
        (out / "server.log").open("w") as log,
        subprocess.Popen(
            [sys.executable, "-m", "mccad.http"],
            env=os.environ
            | {
                "MCCAD_OUT": str(out / "server"),
                "MCCAD_TEAM": "1",
                "MCCAD_TEAM_PORT": str(port),
                "MCCAD_TEAM_CERT": str(cert),
                "MCCAD_TEAM_KEY": str(key),
            },
            stdout=log,
            stderr=log,
        ) as server,
    ):
        try:

            async def ready():
                with connection(url, verify, actor["token"]) as client:
                    for _ in range(80):
                        if server.poll() is not None:
                            raise RuntimeError("Team host exited; see server.log")
                        try:
                            assert post(client, SESSION, {})["project"] == PROJECT
                            return
                        except httpx.ConnectError:
                            await asyncio.sleep(0.1)
                    raise TimeoutError("Team host did not start")

            asyncio.run(ready())
            yield url, cert, verify
        finally:
            server.terminate()
            server.wait(timeout=15)


def invite(out, url, verify, admin, member, role):
    with connection(url, verify, admin["token"]) as client:
        grant = post(
            client,
            "/v2/team/access",
            {
                "change": {"action": "invite", "member": member, "role": role},
            },
        )
    dest = out / f".{member}.token"
    redeem_invitation(url, dest, verify, grant["invitation"])
    return dest


@asynccontextmanager
async def peer(root, executable, url, ca, token_file):
    args = ["--team-mcp"] if executable else ["-m", "mccad.team_client"]
    params = StdioServerParameters(
        command=executable or sys.executable,
        args=args,
        env={
            "MCCAD_OUT": str(root),
            "MCCAD_TEAM_URL": url,
            "MCCAD_TEAM_CA_FILE": str(ca),
            "MCCAD_TEAM_TOKEN_FILE": str(token_file),
        },
    )
    async with stdio_client(params) as channel, ClientSession(*channel) as session:
        await session.initialize()
        allowed = {tool.name for tool in (await session.list_tools()).tools}

        async def call(tool, request, *, fails=None):
            answer = await session.call_tool(tool, {"request": request})
            if fails is not None:
                if not answer.isError or fails not in str(answer.content):
                    raise RuntimeError(answer.content)
                return fails
            if answer.isError:
                raise RuntimeError(answer.content)
            return answer.structuredContent

        yield call, allowed


def accept(draft):
    return {"project": PROJECT, "preview": draft["handle"], "revision": draft["revision"]}


def edit(base, value):
    return {"project": PROJECT, "key": f"width-{value}", "base": base, "operations": [width(value)]}


async def reopen(root, copy, executable):
    import base64

    path = Path(copy["file"])
    payload = path.read_bytes()
    source = {
        "format": "mccad",
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    assert source["sha256"] == copy["sha256"]
    async with workspace(root, executable) as call:
        received = await call(
            "artifact_register",
            source
            | {
                "offset": 0,
                "data_base64": base64.b64encode(payload).decode(),
            },
        )
        assert received["received"] == len(payload)
        imported = await call("project_import", source)
        assert imported["head"] == copy["revision"]
        return await call("revision_build", {"project": PROJECT, "revision": copy["revision"]})


def compact(manifest):
    return {
        k: manifest[k]
        for k in ("run", "revision", "sha256", "mass_g", "interference_count")
        if k in manifest
    }


async def collaborate(out, executable, url, ca, verify, owner):
    editor = invite(out, url, verify, owner, "editor", "editor")
    second = invite(out, url, verify, owner, "second_editor", "editor")
    reviewer = invite(out, url, verify, owner, "reviewer", "approver")
    reader = invite(out, url, verify, owner, "viewer", "viewer")
    async with (
        peer(out / "editor", executable, url, ca, editor) as (first, first_tools),
        peer(out / "second", executable, url, ca, second) as (other, _),
        peer(out / "viewer", executable, url, ca, reader) as (view, view_tools),
        peer(out / "reviewer", executable, url, ca, reviewer) as (review, review_tools),
    ):
        assert "change_commit" in first_tools and "change_commit" not in view_tools
        assert "release_authorize" in review_tools and "release_authorize" not in first_tools
        initial = await first(
            "change_preview",
            {
                "project": PROJECT,
                "key": "shared-start",
                "source": fixture(),
                "metadata": intent(),
            },
        )
        await first("change_commit", accept(initial))
        base = initial["revision"]
        viewed = await view("project_open", {"project": PROJECT, "revision": base})
        assert viewed["revision"] == base
        note = await review(
            "review_comment",
            {
                "review": {
                    "action": "add",
                    "revision": base,
                    "anchor": {"kind": "occurrence", "id": "front"},
                    "body": "Increase plate width while keeping the 12 mm service gap.",
                }
            },
        )
        blocked = await first("change_preview", edit(base, 82))
        assert not blocked["can_commit"] and blocked["interference_count"] == 1
        stale = await other("change_preview", edit(base, 55))
        winning = await first("change_preview", edit(base, 60))
        assert winning["can_commit"] and winning["interference_count"] == 0
        accepted = await first("change_commit", accept(winning))
        verdict = await other("change_commit", accept(stale), fails="HTTP 409")
        pin = {"project": PROJECT, "revision": accepted["revision"]}
        resolved = await first(
            "review_comment", {"review": {"action": "resolve", "comment": note["id"]}}
        )
        assert resolved["resolved_by"] == "editor"
        reader_copy = await view("team_checkout", pin)
        second_copy = await other("team_checkout", pin)
        assert reader_copy["sha256"] == second_copy["sha256"]
        with connection(url, verify, owner["token"]) as client:
            post(client, "/v2/team/access", {"change": {"action": "revoke", "member": "viewer"}})
            events = post(client, "/v2/team/audit", {"limit": 100})["events"]
        revoked = await view("project_open", pin, fails="HTTP 401")
    local = await reopen(out / "offline", reader_copy, executable)
    reopened_step = out / "offline" / "v2" / local["run"] / "assembly.step"
    solids = sorted(
        cq.importers.importStep(str(reopened_step)).solids().vals(), key=lambda s: s.Center().x
    )
    service_gap = solids[1].BoundingBox().xmin - solids[0].BoundingBox().xmax
    assert len(solids) == 2 and all(s.isValid() for s in solids)
    assert abs(service_gap - 15) < 0.001
    assert any(e["action"] == "revision.conflict" for e in events)
    trace = {
        "project": PROJECT,
        "baseline": compact(initial),
        "conflict": compact(blocked),
        "selected": compact(winning),
        "reopened": compact(local),
        "reviewed_issue": note["body"],
        "reviewed_occurrence": note["anchor_id"],
        "reviewed_revision": base,
        "applied_revision": accepted["revision"],
        "reader_checkout_sha256": reader_copy["sha256"],
        "second_editor_checkout_sha256": second_copy["sha256"],
        "stale_edit": verdict,
        "revoked_access": revoked,
        "step_solids": len(solids),
        "service_gap_mm": service_gap,
        "audit": events,
    }
    (out / "team-evidence.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--app")
    args = parser.parse_args()
    destination = args.output.resolve()
    destination.mkdir(mode=0o700)
    owner = administrative_actor(destination / "server", PROJECT, "owner", 3600)
    with host(destination, owner) as (origin, ca, trust):
        result = asyncio.run(collaborate(destination, args.app, origin, ca, trust, owner))
    print(result["applied_revision"])
