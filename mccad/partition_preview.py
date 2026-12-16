"""Review one STEP or preview an explicitly requested blind-hole alternative over MCP."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from .design_guard import _bores, intervals, screen
from .goal_review import render_review


def _read(path):
    import cadquery as cq

    shape = cq.Compound.makeCompound(cq.importers.importStep(str(path)).vals())
    if len(shape.Solids()) != 1 or not shape.isValid():
        raise ValueError("Select one valid solid.")
    return shape.Solids()[0]


def _match(bore, flag):
    d, o, r, lo, hi, _ = bore
    sign = 1 if d @ flag["direction"] > 0 else -1
    entry = o + d * (lo if sign == 1 else hi)
    if (
        abs(2 * r - flag["diameter_mm"]) < 0.0001
        and np.linalg.norm(entry - flag["entry"]) < 0.0001
        and np.linalg.norm(sign * d - flag["direction"]) < 0.0001
    ):
        return entry, sign * d, r


def _partition(bores, flag, wall):
    import cadquery as cq

    ((entry, direction, r),) = [m for b in bores if (m := _match(b, flag))]
    mains = []
    for axis, origin, radius, lo, hi, _ in bores:
        if abs(radius * 2 - flag["bore_mm"]) > 0.0001 or abs(direction @ axis) > 1e-7:
            continue
        station = axis @ (entry - origin)
        center = origin + axis * station
        distance = (center - entry) @ direction - radius
        if (
            lo + r < station < hi - r
            and np.linalg.norm(entry + direction * (distance + radius) - center) < 1e-5
            and abs(distance - flag["distance_to_bore_mm"]) < 0.0001
        ):
            mains.append((axis, center, radius, distance))
    if len(mains) != 1:
        raise ValueError("Requires one centered, perpendicular intersection away from bore ends.")
    axis, center, radius, distance = mains[0]
    depth = distance - wall
    if depth <= 0.1:
        raise ValueError("Requested partition would close the entry.")
    cylinder = cq.Solid.makeCylinder
    keep_open = cylinder(radius, 2 * r, cq.Vector(*(center - r * axis)), cq.Vector(*axis))
    blank = cylinder(
        r, wall + radius / 2, cq.Vector(*(entry + direction * depth)), cq.Vector(*direction)
    )
    return blank.cut(keep_open), keep_open, entry, direction, depth, distance, flag["id"]


def isolate(source, destination, ids, wall):
    """Produce a separate STEP. Check the exact persisted geometry before retaining it."""
    if not ids or len(set(ids)) != len(ids) or not 0 < wall <= 1000:
        raise ValueError("Choose unique opening IDs and a finite positive wall.")
    original = _read(source)
    report = screen(original)
    openings = {f["id"]: f for f in report["issues"] if f["kind"] == "open_into_bore"}
    if report["partial"] or not set(ids).issubset(openings):
        raise ValueError("Review this STEP and select only detected open paths.")
    bores = _bores(original)
    tools = [_partition(bores, openings[i], wall) for i in ids]
    shape = original
    for plug, *_ in tools:
        shape = shape.fuse(plug).clean()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "option.step"
        shape.exportStep(str(path))
        saved = _read(path)
        measurements = []
        for _, keep_open, entry, direction, depth, distance, flag in tools:
            spans = intervals(saved, entry, direction, distance + 0.05)
            if (
                len(spans) != 1
                or not np.allclose(spans[0], [depth, distance], atol=1e-5, rtol=0)
                or sum(abs(s.Volume()) for s in saved.intersect(keep_open).Solids()) > 1e-5
            ):
                raise ValueError("Could not verify the partition and local bore clearance.")
            measurements.append(
                {
                    "id": flag,
                    "entry": openings[flag]["entry"],
                    "depth_mm": round(spans[0][0], 5),
                    "center_material_mm": round(spans[0][1] - spans[0][0], 5),
                }
            )
        added = saved.Volume() - original.Volume()
        if added <= 0:
            raise ValueError("Expected added material.")
        result = render_review(saved, destination, "option")
        result.update(
            measurements=measurements,
            added_mm3=round(added, 4),
            step_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        with (destination / "option.step").open("xb") as f:
            f.write(path.read_bytes())
    return result


def scoped(source, destination):
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("outpace-goal-preview")
    pinned = hashlib.sha256(source.read_bytes()).hexdigest()

    @server.tool()
    def review_goal(
        message: str, isolate_ids: list[str], wall_mm: float = 1.0
    ) -> dict[str, object]:
        """Review a user-selected file. Only named openings get a separate blind-hole alternative."""
        if not message.strip() or hashlib.sha256(source.read_bytes()).hexdigest() != pinned:
            raise ValueError("Supply the review request and unchanged STEP.")
        destination.mkdir(mode=0o700, parents=True, exist_ok=False)
        before = render_review(_read(source), destination, "before")
        result = {"source_sha256": pinned, "request": message, "before": before, "applied": False}
        if isolate_ids:
            result["alternative"] = isolate(source, destination, isolate_ids, wall_mm)
            result["assumption"] = (
                "User prioritizes isolation. Flat bottoms, nominal center wall in mm. Verify intended hole function, thread engagement, tooling and tolerances before approval."
            )
        (destination / "option.json").write_text(json.dumps(result, indent=2))
        return result

    return server


async def invoke(args):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = {
        k: os.environ[k]
        for k in ("PYTHONPATH", "PYTHONHOME", "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE")
        if k in os.environ
    }
    params = StdioServerParameters(
        command=sys.executable,
        args=["-P", "-m", __spec__.name, str(args.source), str(args.destination), "--serve"],
        env=env,
    )
    started = time.monotonic()
    async with stdio_client(params) as (rx, tx), ClientSession(rx, tx) as client:
        await client.initialize()
        reply = await client.call_tool(
            "review_goal",
            {"message": args.message, "isolate_ids": args.isolate, "wall_mm": args.wall},
        )
        if reply.isError:
            raise ValueError(reply.content[0].text)
        print(
            json.dumps(
                {
                    "seconds": round(time.monotonic() - started, 3),
                    "tool": "review_goal",
                    "data": reply.structuredContent or json.loads(reply.content[0].text),
                }
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, help="New review directory")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--isolate", nargs="+", default=[])
    parser.add_argument("--message", default="Review this STEP for openings and thin partitions.")
    parser.add_argument("--wall", type=float, default=1.0)
    args = parser.parse_args()
    if args.serve:
        scoped(args.source.resolve(), args.destination.absolute()).run()
    else:
        asyncio.run(invoke(args))
