"""Build and revise an exact arc-ended fixture through Outpace's MCP tools."""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from examples.first_part import mm, profile

PROJECT = "arc-guide"


def path_request():
    return {
        "profile": "path",
        "z": mm(0),
        "height": mm(8),
        "path": {
            "points": ["a", "b", "c", "d", "e", "midline"],
            "segments": [
                {"kind": "line", "start": "a", "end": "b"},
                {"kind": "arc", "start": "b", "via": "c", "end": "d"},
                {"kind": "line", "start": "d", "end": "e"},
                {"kind": "line", "start": "e", "end": "a"},
            ],
            "constraints": {
                "origin_x": {"kind": "x", "point": "a", "value": 0},
                "origin_y": {"kind": "y", "point": "a", "value": 0},
                "reach": {"kind": "dx", "first": "a", "second": "b", "value": 60},
                "bottom": {"kind": "horizontal", "first": "a", "second": "b"},
                "top": {"kind": "horizontal", "first": "d", "second": "e"},
                "left": {"kind": "vertical", "first": "a", "second": "e"},
                "arc_ends": {"kind": "vertical", "first": "b", "second": "d"},
                "depth": {"kind": "dy", "first": "b", "second": "d", "value": 30},
                "arc_projection": {"kind": "dx", "first": "b", "second": "c", "value": 15},
                "midline_x": {"kind": "vertical", "first": "a", "second": "midline"},
                "midline_y": {"kind": "dy", "first": "a", "second": "midline", "value": 15},
                "arc_level": {"kind": "horizontal", "first": "c", "second": "midline"},
            },
        },
    }


def read_edges(out, preview):
    import cadquery as cq

    path = out / "v2" / preview["run"] / "part-guide.step"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != preview["sha256"][path.name]:
        raise ValueError("Unexpected guide STEP hash")
    shape = cq.importers.importStep(str(path))
    face = shape.faces(">Z").val()
    return {
        "source_sha256": digest,
        "wires": [[edge.positionAt(i / 72).toTuple() for i in range(73)] for edge in face.Edges()],
    }


async def run(out, executable=None):
    out = out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")
    out.mkdir(parents=True, exist_ok=True)
    server = StdioServerParameters(
        command=executable or sys.executable,
        args=["--mcp"] if executable else ["-m", "mccad.mcp"],
        env={"MCCAD_OUT": str(out)},
    )
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()

        async def call(name, request):
            reply = await session.call_tool(name, {"request": request})
            if reply.isError:
                raise RuntimeError(reply.content)
            return reply.structuredContent

        async def approve(candidate):
            return await call(
                "change_commit",
                {
                    "project": PROJECT,
                    "revision": candidate["revision"],
                    "preview": candidate["handle"],
                },
            )

        request = path_request()
        solved = await call("sketch_solve", request)
        constraints = request["path"]["constraints"]
        reach = constraints.pop("reach")
        free = await call("sketch_solve", request)
        constraints["reach"] = reach
        constraints["extra_reach"] = reach | {"value": 65}
        contradiction = await call("sketch_solve", request)
        del constraints["extra_reach"]
        bore = await call("sketch_solve", profile("circle", -1, 10, x=10, y=15, radius=3))

        graph = {
            "version": "model.v1",
            "unit": "mm",
            "features": {
                "outline": solved["feature"],
                "bore": bore["feature"],
                "drilled": {"op": "cut", "stock": "outline", "tool": "bore"},
                "stop_blank": {"op": "box", "origin": [0, 0, 0], "size": [11, 14, 8]},
            },
            "parts": {
                "guide": {"body": "drilled", "density_kg_m3": 2700},
                "stop": {"body": "stop_blank", "density_kg_m3": 2700},
            },
            "occurrences": {
                "guide": {"part": "guide", "origin": [0, 0, 0]},
                "stop": {"part": "stop", "origin": [81, 8, 0]},
            },
        }
        initial = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "initial",
                "source": {"kind": "custom.v1", "graph": graph},
            },
        )
        base = (await approve(initial))["revision"]
        edit = {"op": "sketch.dimension", "id": "outline", "dimension": "reach", "value": mm(74)}

        async def trial(key, operations):
            return await call(
                "change_preview",
                {
                    "project": PROJECT,
                    "base": base,
                    "key": key,
                    "operations": operations,
                },
            )

        clash = await trial("clash", [edit])
        shorter = await trial("shorter", [edit | {"value": mm(63)}])
        shifted = await trial(
            "shift-stop",
            [
                edit,
                {"op": "occurrence.place", "id": "stop", "origin_mm": [94, 8, 0]},
            ],
        )
        chosen = await approve(shifted)
        exported = await call(
            "revision_build", {"project": PROJECT, "revision": chosen["revision"]}
        )

    events = {
        "initial": initial,
        "clash": clash,
        "shorter": shorter,
        "shifted": shifted,
        "exported": exported,
    }
    for event in events.values():
        event.pop("handle", None)
    trace = events | {
        "solved": solved,
        "free": free,
        "contradiction": contradiction,
        "edges": read_edges(out, initial),
    }
    (out / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    args = parser.parse_args()
    executable = os.fspath(args.app_executable.resolve()) if args.app_executable else None
    result = asyncio.run(run(args.workspace, executable))
    print(result["exported"]["run"])
