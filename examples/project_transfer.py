"""Pass an editable fixture between two isolated Outpace workspaces over MCP."""

import argparse
import asyncio
import base64
import hashlib
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROJECT = "sensor-fixture"


def fixture():
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": {
                "outline": {
                    "op": "rectangle_extrude",
                    "origin": [0, 0, 0],
                    "size": [48, 36],
                    "height": 8,
                },
                "pilot": {"op": "cylinder", "origin": [12, 18, -1], "radius": 3, "height": 10},
                "slot": {"op": "cylinder", "origin": [35, 18, -1], "radius": 3, "height": 10},
                "hole_one": {"op": "cut", "stock": "outline", "tool": "pilot"},
                "finished": {"op": "cut", "stock": "hole_one", "tool": "slot"},
            },
            "parts": {"plate": {"body": "finished", "density_kg_m3": 2700}},
            "occurrences": {
                "front": {"part": "plate", "origin": [0, 0, 0]},
                "rear": {"part": "plate", "origin": [75, 0, 0]},
            },
        },
    }


def intent():
    return {
        "title": "Sensor fixture",
        "intent": "Support two sensor mounting plates with a clear service gap.",
        "requirements": {
            "service_gap": {
                "description": "Maintain service access between the plates.",
                "comparison": "at_least",
                "target": {"value": 12, "unit": "mm"},
            },
        },
        "interfaces": {
            "first_mount": {
                "description": "Mounting hole axis at stock top",
                "point_mm": [12, 18, 8],
            },
        },
        "properties": {"stock": "Aluminum plate"},
    }


@asynccontextmanager
async def workspace(path, executable, *, env=None):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    params = StdioServerParameters(
        command=executable or sys.executable,
        args=["--mcp"] if executable else ["-m", "mccad.mcp"],
        env=(env or {}) | {"MCCAD_OUT": str(path)},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()

        async def call(name, request):
            reply = await session.call_tool(name, {"request": request})
            if reply.isError:
                raise RuntimeError(reply.content)
            return reply.structuredContent

        yield call


def width(value):
    return {
        "op": "sketch.dimension",
        "id": "outline",
        "dimension": "width",
        "value": {"value": value, "unit": "mm"},
    }


async def checked_edit(call, source):
    draft = await call("change_preview", {"project": PROJECT, **source})
    accepted = await call(
        "change_commit",
        {
            "project": PROJECT,
            "revision": draft["revision"],
            "preview": draft["handle"],
        },
    )
    draft.pop("handle")
    return draft, accepted


async def transfer(out, executable=None):
    out = out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty demonstration workspace")
    async with workspace(out / "source", executable) as call:
        blank, first = await checked_edit(
            call, {"key": "initial", "source": fixture(), "metadata": intent()}
        )
        exported, second = await checked_edit(
            call, {"key": "wider", "base": first["revision"], "operations": [width(54)]}
        )
        package = await call("project_bundle", {"project": PROJECT, "revision": second["revision"]})
        payload = bytearray()
        while len(payload) < package["size"]:
            chunk = await call(
                "artifact_read",
                {"handle": package["handle"], "name": package["name"], "offset": len(payload)},
            )
            payload.extend(base64.b64decode(chunk["base64"], validate=True))
        checksum = hashlib.sha256(payload).hexdigest()
        assert checksum == package["sha256"][package["name"]]
        (out / "sensor-fixture.mccad").write_bytes(payload)

    async with workspace(out / "recipient", executable) as call:
        source = {"format": "mccad", "size": len(payload), "sha256": checksum}
        offset = 0
        while offset < len(payload):
            receipt = await call(
                "artifact_register",
                source
                | {
                    "offset": offset,
                    "data_base64": base64.b64encode(payload[offset : offset + 46080]).decode(),
                },
            )
            offset = receipt["received"]
        imported = await call("project_import", source)
        assert imported["head"] == second["revision"]
        versions = await call("revision_list", {"project": PROJECT, "revision": imported["head"]})
        handoff = await call("project_open", {"project": PROJECT, "revision": imported["head"]})
        prior = await call("revision_build", {"project": PROJECT, "revision": imported["head"]})
        assert handoff["metadata"]["requirements"]["service_gap"]["target"]["value"] == 12
        assert [item["revision"] for item in versions["history"]] == [
            second["revision"],
            first["revision"],
        ]
        _, edited = await checked_edit(
            call, {"key": "recipient-edit", "base": imported["head"], "operations": [width(60)]}
        )
        final = await call("revision_build", {"project": PROJECT, "revision": edited["revision"]})
        difference = await call(
            "revision_diff",
            {"project": PROJECT, "first": imported["head"], "second": edited["revision"]},
        )
    for artifact in (package, prior, final):
        artifact.pop("handle")
    trace = {
        "initial": blank,
        "exported": exported,
        "package": package,
        "import": imported,
        "versions": versions,
        "intent": handoff,
        "reopened": prior,
        "final": final,
        "difference": difference,
    }
    (out / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    args = parser.parse_args()
    executable = os.fspath(args.app_executable.resolve()) if args.app_executable else None
    print(asyncio.run(transfer(args.workspace, executable))["final"]["revision"])
