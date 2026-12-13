"""Machine a mirrored fixture plate through revisioned MCP feature stacks."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROJECT = "counterbore-fixture"


def fixture_source():
    pattern = {
        "kind": "drill",
        "datum": "raise_top",
        "center": [12, 12],
        "diameter": 6,
        "counterbore": {"diameter": 11, "depth": 3},
        "pattern": {"count": [2, 2], "pitch": [38, 18]},
    }
    graph = {
        "version": "model.v1",
        "unit": "mm",
        "features": {
            "blank": {
                "op": "rectangle_extrude",
                "origin": [0, 0, 0],
                "size": [64, 42],
                "height": 10,
            },
            "cap": {"op": "box", "origin": [0, 0, 10], "size": [64, 42, 2]},
            "plate": {
                "op": "feature_stack",
                "base": "blank",
                "steps": [
                    {
                        "id": "raise_top",
                        "suppressed": True,
                        "operation": {"kind": "fuse", "tool": "cap"},
                    },
                    {"id": "screw_seats", "suppressed": True, "operation": pattern},
                    {
                        "id": "edges",
                        "suppressed": True,
                        "operation": {"kind": "fillet", "radius": 3},
                    },
                ],
            },
            "mirror": {"op": "mirror", "source": "plate", "plane": "yz", "offset": 0},
        },
        "parts": {
            "plate": {"body": "plate", "density_kg_m3": 2700},
            "mirror": {"body": "mirror", "density_kg_m3": 2700},
        },
        "occurrences": {
            "right": {"part": "plate", "origin": [5, 0, 0]},
            "left": {"part": "mirror", "origin": [-5, 0, 0]},
        },
    }
    return {"kind": "custom.v1", "graph": graph}


async def run(out, executable=None):
    out = out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    params = StdioServerParameters(
        command=executable or sys.executable,
        args=["--mcp"] if executable else ["-m", "mccad.mcp"],
        env={"MCCAD_OUT": str(out)},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(tool, request):
            result = await client.call_tool(tool, {"request": request})
            if result.isError:
                raise RuntimeError(result.content)
            return result.structuredContent

        async def accept(result):
            return await call(
                "change_commit",
                {
                    "project": PROJECT,
                    "preview": result["handle"],
                    "revision": result["revision"],
                },
            )

        source = fixture_source()
        blank = await call("change_preview", {"project": PROJECT, "key": "blank", "source": source})
        base = (await accept(blank))["revision"]

        async def change(key, operations, tool="change_preview"):
            return await call(
                tool,
                {
                    "project": PROJECT,
                    "base": base,
                    "key": key,
                    "operations": operations,
                },
            )

        enable = [
            {"op": "feature.suppress", "id": "plate", "step": step, "suppressed": False}
            for step in ("raise_top", "screw_seats", "edges")
        ]
        raised = await change("raised", enable[:1])
        prepared = await change("drilled", enable[:2])
        first = await change("rounded", enable)
        base = (await accept(first))["revision"]
        reordered = {
            "op": "feature.reorder",
            "id": "plate",
            "steps": ["screw_seats", "raise_top", "edges"],
        }
        blocked = await change("bad-order", [reordered], "feature_plan")
        seat = source["graph"]["features"]["plate"]["steps"][1]["operation"]
        seat["counterbore"]["depth"] = 4
        deeper = {"op": "feature.step.replace", "id": "plate", "step": "screw_seats", "value": seat}
        square = await change(
            "square",
            [
                deeper,
                {"op": "feature.suppress", "id": "plate", "step": "edges", "suppressed": True},
            ],
        )
        bevel = {
            "op": "feature.step.replace",
            "id": "plate",
            "step": "edges",
            "value": {"kind": "chamfer", "distance": 2},
        }
        edits = [
            deeper,
            bevel,
            {
                "op": "feature.reorder",
                "id": "plate",
                "steps": ["raise_top", "edges", "screw_seats"],
            },
        ]
        planned = await change("beveled", edits, "feature_plan")
        selected = await change("beveled", edits)
        final = await accept(selected)
        exported = await call("revision_build", {"project": PROJECT, "revision": final["revision"]})
        tree = await call("model_tree", {"project": PROJECT, "revision": final["revision"]})

    trace = {
        "blank": blank,
        "raised": raised,
        "drilled": prepared,
        "rounded": first,
        "blocked": blocked,
        "square": square,
        "beveled": selected,
        "plan": planned,
        "final": exported,
        "tree": tree,
    }
    for item in trace.values():
        item.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    args = parser.parse_args()
    executable = os.fspath(args.app_executable.resolve()) if args.app_executable else None
    print(asyncio.run(run(args.workspace, executable))["final"]["run"])
