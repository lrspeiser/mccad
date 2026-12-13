"""Qualify a packaged Mac build offline using two throwaway CAD workspaces."""

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import plistlib
import signal
import subprocess
import sys
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path
from time import monotonic

from cadquery import importers
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from examples.project_transfer import PROJECT, checked_edit, fixture, intent, width

SANDBOX = ["/usr/bin/sandbox-exec", "-p", "(version 1) (allow default) (deny network*)"]
LAUNCH = """
import os, pathlib, sys
pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))
os.execv(sys.argv[2], sys.argv[2:])
"""
NETWORK_PROBE = """
import errno, socket
with socket.socket() as sock:
    try:
        sock.connect(('127.0.0.1', 1))
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.EACCES):
            raise
    else:
        raise RuntimeError('Outbound connection was permitted')
"""


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def binary(app):
    with (app / "Contents/Info.plist").open("rb") as file:
        info = plistlib.load(file)
    return app / "Contents/MacOS" / info["CFBundleExecutable"], info["CFBundleShortVersionString"]


def run_offline(executable, workspace, *args):
    return subprocess.run(
        [*SANDBOX, str(executable), *args],
        env=os.environ | {"MCCAD_OUT": str(workspace)},
        capture_output=True,
        text=True,
        check=True,
        timeout=180,
    ).stdout


@asynccontextmanager
async def mcp(executable, workspace, pid_file=None):
    command = SANDBOX + [str(executable), "--mcp"]
    if pid_file:
        command = [sys.executable, "-c", LAUNCH, str(pid_file), *command]
    params = StdioServerParameters(
        command=command[0], args=command[1:], env={"MCCAD_OUT": str(workspace)}
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        initialized = await session.initialize()

        async def call(name, request):
            reply = await session.call_tool(name, {"request": request})
            check(not reply.isError, f"{name}: {reply.content}")
            return reply.structuredContent

        yield call, initialized.protocolVersion


def artifact(bundle):
    return {key: bundle[key] for key in ("run", "revision", "sha256")}


def read_step(directory, bundle):
    step = directory / "v2" / bundle["run"] / "assembly.step"
    checksum = hashlib.sha256(step.read_bytes()).hexdigest()
    check(checksum == bundle["sha256"][step.name], "STEP differs from its signed manifest")
    solids = importers.importStep(str(step)).solids().vals()
    check(len(solids) == 2 and all(s.isValid() for s in solids), "Expected two valid STEP solids")
    spans = sorted((s.BoundingBox().xmin, s.BoundingBox().xmax) for s in solids)
    return {"sha256": checksum, "solids": len(solids), "gap_mm": spans[1][0] - spans[0][1]}


async def qualify(previous_app, app, out):
    out.mkdir(parents=True, exist_ok=False)
    source, restored = out / "source", out / "restored"
    source.mkdir()
    restored.mkdir()
    archive = out / "sensor-fixture.mccad"
    previous, previous_version = binary(previous_app)
    current, current_version = binary(app)
    check(previous_version != current_version, "Use different builds to qualify an update")
    start = monotonic()
    async with mcp(previous, source) as (call, _):
        initial, accepted = await checked_edit(
            call, {"key": "initial", "source": fixture(), "metadata": intent()}
        )
        base = accepted["revision"]
    original_archive = json.loads(
        await asyncio.to_thread(
            run_offline, previous, source, "--project", "save", PROJECT, base, str(archive)
        )
    )
    check(
        original_archive["revision_count"] == 1, "Expected one saved revision from the previous app"
    )
    saved_seconds = monotonic() - start

    pid_file = out / "preview-server.pid"
    start = monotonic()
    async with mcp(current, source, pid_file) as (call, protocol):
        reopened = await call("revision_read", {"project": PROJECT})
        check(reopened["revision"] == base, "New app did not see the previous app's revision")
        request = {"project": PROJECT, "base": base}
        clash = await call("change_preview", request | {"key": "clash", "operations": [width(80)]})
        check(not clash["can_commit"], "Clashing preview was allowed to commit")
        repair = await call(
            "change_preview", request | {"key": "repair", "operations": [width(60)]}
        )
        check(repair["can_commit"], "The repaired candidate was blocked")
        os.kill(int(pid_file.read_text()), signal.SIGKILL)
    pid_file.unlink()
    preview_seconds = monotonic() - start

    start = monotonic()
    async with mcp(current, source) as (call, _):
        head = await call("revision_read", {"project": PROJECT})
        check(head["revision"] == base, "Interrupting an uncommitted preview changed the head")
        accepted = await call(
            "change_commit",
            {"project": PROJECT, "revision": repair["revision"], "preview": repair["handle"]},
        )
        final = accepted["revision"]
        check(final == repair["revision"], "The recovered preview committed a different revision")
        fit = await call(
            "assembly_check_fit",
            {
                "project": PROJECT,
                "revision": final,
                "pairs": [{"first": "front", "second": "rear", "minimum_mm": 12}],
            },
        )
        check(fit["fit"]["pairs"][0]["passed"], "The committed repair failed the service clearance")
    recovered_seconds = monotonic() - start

    start = monotonic()
    opened = json.loads(
        await asyncio.to_thread(run_offline, current, restored, "--project", "open", str(archive))
    )
    check(
        opened["imported_head"] == base and opened["revision_count"] == 1,
        "Older archive failed to restore",
    )
    async with mcp(current, restored) as (call, _):
        prior = await call("revision_build", {"project": PROJECT, "revision": base})
    readback = read_step(source, fit)
    restored_step = read_step(restored, prior)
    check(math.isclose(readback["gap_mm"], 15, abs_tol=1e-6), "Repair STEP gap differs from 15 mm")
    check(
        math.isclose(restored_step["gap_mm"], 27, abs_tol=1e-6),
        "Restored STEP gap differs from 27 mm",
    )
    restore_seconds = monotonic() - start

    start = monotonic()
    viewer = (await asyncio.to_thread(run_offline, current, source, "--viewer-check")).splitlines()
    check(
        len(viewer) == 2 and all("212 parts" in line for line in viewer),
        "The bundled native samples failed",
    )
    return {
        "platform": {"os": platform.mac_ver()[0], "architecture": platform.machine()},
        "builds": {"previous": previous_version, "current": current_version},
        "mcp": {"transport": "stdio", "protocol": protocol, "python_sdk": version("mcp")},
        "network": "outbound_sockets_denied",
        "recovery": "unaccepted_preview_survived_server_sigkill_and_committed_after_restart",
        "initial": artifact(initial),
        "clash": artifact(clash),
        "repair": artifact(repair),
        "final": artifact(fit),
        "restored": artifact(prior),
        "current_step": readback,
        "restored_step": restored_step,
        "viewer": viewer,
        "seconds": {
            "previous_build_and_save": round(saved_seconds, 3),
            "new_build_previews": round(preview_seconds, 3),
            "restart_commit_and_fit": round(recovered_seconds, 3),
            "archive_restore_and_readback": round(restore_seconds, 3),
            "native_viewer_sample_check": round(monotonic() - start, 3),
        },
    }


async def timed_qualification(previous_app, app, output):
    return await asyncio.wait_for(qualify(previous_app, app, output), timeout=600)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous_app", type=Path)
    parser.add_argument("current_app", type=Path)
    parser.add_argument(
        "output", type=Path, help="New directory for the replay and qualification trace"
    )
    args = parser.parse_args()
    output = args.output.resolve()
    subprocess.run([*SANDBOX, sys.executable, "-c", NETWORK_PROBE], check=True, timeout=10)
    trace = asyncio.run(
        timed_qualification(args.previous_app.resolve(), args.current_app.resolve(), output)
    )
    (output / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    print(output / "trace.json")
