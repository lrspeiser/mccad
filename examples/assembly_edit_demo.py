"""Build and edit a nested non-FRC positioning fixture through MCP stdio."""

import asyncio
import base64
import json
import os
import sys
from pathlib import Path

import cadquery as cq
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mccad.imports import install


def fixture(root):
    def box(x, y, z, thickness, width, height):
        return cq.Solid.makeBox(thickness, width, height, (x, y, z))

    def drilled(width, depth, bore):
        body = box(-width / 2, -depth / 2, 0, width, depth, 22)
        for x in [-width / 2 + 8, width / 2 - 8]:
            for y in [-depth / 2 + 9, depth / 2 - 9]:
                body = body.cut(cq.Solid.makeCylinder(3.6, 24, (x, y, -1)))
        return body.cut(cq.Solid.makeCylinder(bore, 24, (0, 0, -1)))

    deck = cq.Assembly(name="Test stand")
    base = box(-132, -73, 0, 264, 146, 12)
    for x in [-111, 111]:
        for y in [-53, 53]:
            base = base.cut(cq.Solid.makeCylinder(5, 14, (x, y, -1)))
    deck.add(base, name="Slotted base", color=cq.Color(0.16, 0.20, 0.24))
    rail_pair = cq.Assembly(name="Linear guides")
    rail = box(-117, -5, 0, 234, 10, 7)
    for pos, y in [("front rail", -27), ("rear rail", 27)]:
        rail_pair.add(rail, name=pos, loc=cq.Location((0, y, 0)), color=cq.Color(0.53, 0.58, 0.65))
    deck.add(rail_pair, loc=cq.Location((0, 0, 12)))
    block = drilled(44, 74, 10)
    screw = cq.Solid.makeCylinder(3, 3, (0, 0, 0))
    for name, x in [("Travel carriage", -62), ("Fixed carriage", 60)]:
        carriage = cq.Assembly(name=name)
        carriage.add(block, name="Adapter", color=cq.Color(0.06, 0.34, 0.50))
        for j, y in enumerate([-28, 28]):
            carriage.add(
                screw,
                loc=cq.Location((-14, y, 22)),
                name=f"Pin {j}",
                color=cq.Color(0.60, 0.66, 0.68),
            )
        deck.add(carriage, loc=cq.Location((x, 0, 19)))
    deck.add(box(-25, -23, 48, 49, 46, 7), name="Shipping guard", color=cq.Color(0.75, 0.16, 0.06))
    deck.export(str(root / "fixture.step"))
    (drilled(58, 74, 17)).exportBrep(str(root / "wide-adapter.brep"))
    pad = cq.Assembly(name="Probe stop")
    stop = box(-10, -19, 0, 20, 38, 19).cut(cq.Solid.makeCylinder(4, 26, (0, 0, -1)))
    pad.add(stop, name="Probe stop base", color=cq.Color(0.84, 0.36, 0.045))
    pad.export(str(root / "stop.step"))


def arguments(rows, wider, pad):
    groups = {r["names"][-2]: r["id"].rsplit(".", 1)[0] for r in rows if len(r["names"]) > 2}
    parts = {(r["names"][-2], r["names"][-1]): r["id"] for r in rows}
    return [
        {"op": "suppress", "target": parts[("Test stand", "Shipping guard")]},
        {"op": "move", "target": groups["Travel carriage"], "pose": {"translation_mm": [22, 0, 0]}},
        {
            "op": "replace",
            "target": parts[("Fixed carriage", "Adapter")],
            "donor": wider,
            "name": "Wide adapter",
        },
        {
            "op": "insert",
            "donor": pad,
            "name": "Probe stop",
            "pose": {"translation_mm": [4, -1, 12]},
        },
    ]


async def demo(root):
    root.mkdir(parents=True, exist_ok=True)
    fixture(root)
    source = install(root / "fixture.step")
    wider = install(root / "wide-adapter.brep")
    pad = install(root / "stop.step")
    config = StdioServerParameters(
        command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
    )
    async with stdio_client(config) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(tool, data):
            response = await client.call_tool(tool, {"request": data})
            if response.isError:
                raise ValueError(response.content)
            return response.structuredContent

        async def download(handle, name, target):
            with target.open("wb") as dst:
                offset = 0
                while offset is not None:
                    chunk = await call(
                        "artifact_read",
                        {"handle": handle, "name": name, "offset": offset, "limit": 65536},
                    )
                    dst.write(base64.b64decode(chunk["base64"]))
                    offset = chunk["next_offset"]

        original = await call("assembly_review", {"source": source, "limit": 100})
        operations = arguments(original["items"], wider, pad)
        initial = {"source": source, "operations": operations}
        preview = await call("assembly_edit", initial | {"preview": True})
        assert preview["status"] == "preview"
        assert preview["summary"]["occurrences"] == original["matches"]
        result = await call("assembly_edit", initial | {"preview": False})
        handle = result["handle"]
        revision = await call("assembly_revision", {"handle": handle, "limit": 100})
        assert all(item["properties"]["valid"] for item in revision["items"])
        track = {
            "before": {item["id"]: item for item in original["items"]},
            "after": {item["id"]: item for item in revision["items"]},
        }
        (root / "tracks.json").write_text(json.dumps(track, indent=2) + "\n")
        (root / "request.json").write_text(
            json.dumps(initial | {"preview": False}, indent=2) + "\n"
        )
        await download(original["handle"], "original.glb", root / "original.glb")
        for name in ("assembly.step", "assembly.glb", "reopened.json", "edit-log.json"):
            await download(handle, name, root / name)
        print(result["source"], handle, result["summary"], flush=True)


if __name__ == "__main__":
    asyncio.run(demo(Path(sys.argv[1])))
