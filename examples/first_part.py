"""Build, review and export an optical bench fixture through the real MCP server."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def mm(value):
    return {"value": value, "unit": "mm"}


def profile(kind, z, height, **dimensions):
    return {
        "profile": kind,
        "z": mm(z),
        "height": mm(height),
        "constraints": [
            {"dimension": name, "value": mm(value)} for name, value in dimensions.items()
        ],
    }


async def run(out, executable):
    env = dict(os.environ) | {"MCCAD_OUT": str(out), "MCCAD_DESKTOP": "1"}
    params = StdioServerParameters(
        command=str(executable or sys.executable),
        args=["--mcp"] if executable else ["-m", "mccad.mcp"],
        env=env,
    )
    project = "optical-locator"
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(tool, request):
            reply = await client.call_tool(tool, {"request": request})
            if reply.isError:
                raise RuntimeError(str(reply.content))
            return reply.structuredContent

        async def accept(result):
            return await call(
                "change_commit",
                {"project": project, "preview": result["handle"], "revision": result["revision"]},
            )

        sketch = await call(
            "sketch_solve", profile("rectangle", 0, 6, x=10, y=5, width=50.8, depth=30)
        )
        bore = await call("sketch_solve", profile("circle", -1, 8, x=25, y=15, radius=3))
        graph = {
            "version": "model.v1",
            "unit": "mm",
            "features": {
                "outline": sketch["feature"],
                "bore": bore["feature"],
                "drilled_plate": {"op": "cut", "stock": "outline", "tool": "bore"},
            },
            "parts": {"locator": {"body": "drilled_plate", "density_kg_m3": 2700}},
            "occurrences": {
                "left": {"part": "locator", "origin": [0, 0, 0]},
                "right": {"part": "locator", "origin": [70, 0, 0]},
            },
        }
        draft = await call(
            "change_preview",
            {"project": project, "key": "start", "source": {"kind": "custom.v1", "graph": graph}},
        )
        base = await accept(draft)
        width = {"op": "sketch.dimension", "id": "outline", "dimension": "width", "value": mm(75)}
        edit = {"project": project, "base": base["revision"]}
        clash = await call("change_preview", edit | {"key": "width", "operations": [width]})
        if clash["can_commit"] or not clash["issues"]:
            raise RuntimeError("expected an exact interference in the wide locator layout")
        options = []
        for x in (90, 95):
            move = {"op": "occurrence.place", "id": "right", "origin_mm": [x, 0, 0]}
            options.append(
                await call(
                    "change_preview", edit | {"key": f"locator-{x}", "operations": [width, move]}
                )
            )
        if any(not option["can_commit"] for option in options):
            raise RuntimeError("a proposed repair failed the exact fit check")
        chosen = await accept(options[0])
        final = await call("revision_build", {"project": project, "revision": chosen["revision"]})
        await call("desktop_present", {"handle": final["handle"], "highlights": ["right"]})
    trace = {
        key: {k: v for k, v in result.items() if k != "handle"}
        for key, result in zip(
            ("initial", "clash", "repair", "alternate", "final"),
            (draft, clash, *options, final),
            strict=True,
        )
    }
    trace_path = out / "trace.json"
    trace_path.write_text(json.dumps(trace, indent=2) + "\n")
    with ZipFile(out / "fixture.zip", "x", compression=ZIP_DEFLATED) as archive:
        root = out / "v2" / final["run"]
        for name in [*sorted(final["sha256"]), "manifest.json"]:
            archive.write(root / name, name)
        archive.write(trace_path, "trace.json")
    print(f"Revision {chosen['revision']}. Export {out / 'fixture.zip'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="empty directory for the demo workspace")
    parser.add_argument("--app-executable", type=Path, help="optional Outpace.app executable")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("choose an empty output directory")
    asyncio.run(run(output, args.app_executable))
