"""A non-robot benchmark. Render a small machine slide from its solids, then measure the images over MCP."""

import argparse
import asyncio
import base64
import hashlib
import json
import math
import os
from pathlib import Path

from examples.project_transfer import workspace
from examples.reefscape_report import read


def generate(folder, blocked):
    import cadquery as cq
    import cv2 as cv
    import numpy as np

    from mccad.video_frames import writer

    cv.setNumThreads(1)
    folder.mkdir(exist_ok=True, parents=True)

    def rect(width, depth, height, x, y, z):
        return cq.Solid.makeBox(width, depth, height, (x, y, z))

    # The stop sits across the last 30 mm of planned travel in the first revision.
    parts = {
        "base": rect(200, 84, 5, 0, 18, -5),
        "rail_top": rect(192, 6, 4, 4, 79, 0),
        "rail_bottom": rect(192, 6, 4, 4, 35, 0),
        "stop": rect(14, 7, 6, 150, 68 if blocked else 88, 0),
        "slide": rect(60, 32, 9, 10, 44, 0),
    }
    assembly = cq.Assembly(name="slide-test")
    for name, part in parts.items():
        assembly.add(part, name=name)
    assembly.export(str(folder / "slide.step"))
    scale = 4

    def xy(x, y):
        return (round(64 + scale * x), round(492 - scale * y))

    def draw(img, name, color, shift=0):
        obj = parts[name].BoundingBox()
        a = xy(obj.xmin + shift, obj.ymax)
        b = xy(obj.xmax + shift, obj.ymin)
        cv.rectangle(img, a, b, color, -1)
        cv.rectangle(img, a, b, (70, 57, 44), 2, cv.LINE_AA)

    landmarks = [(5, 22), (195, 22), (195, 98), (5, 98), (103, 96), (77, 24)]
    bg = np.full((540, 928, 3), (246, 244, 238), np.uint8)
    draw(bg, "base", (223, 219, 207))
    for name in ["rail_bottom", "rail_top"]:
        draw(bg, name, (146, 125, 105))
    draw(bg, "stop", (57, 102, 213))
    cv.putText(
        bg, "LINEAR SLIDE     /     SYNTHETIC TEST", (62, 56), 0, 0.77, (72, 48, 25), 2, cv.LINE_AA
    )
    cv.putText(bg, "Fixed stop", (632, 462), 0, 0.62, (50, 77, 180), 2, cv.LINE_AA)
    cv.putText(bg, "Planned stroke    110 mm", (64, 461), 0, 0.65, (72, 48, 25), 2, cv.LINE_AA)
    for x, y in landmarks:
        cv.drawMarker(bg, xy(x, y), (45, 38, 31), cv.MARKER_CROSS, 15, 2)
    target = 80 if blocked else 110
    with writer(folder / "bench.mp4", 928, 540, 20) as stream:
        for i in range(120):
            # Controlled motion with rest at both ends. Only the rendered video goes to the tracker.
            t = min(1, max(0, (i - 10) / 65))
            delta = target * (0.5 - 0.5 * math.cos(t * math.pi))
            img = bg.copy()
            draw(img, "slide", (173, 141, 65), delta)
            x, y = xy(40 + delta, 60)
            cv.rectangle(img, (x - 24, y - 24), (x + 24, y + 24), (36, 28, 22), -1)
            cv.circle(img, (x, y), 16, (242, 242, 242), -1, cv.LINE_AA)
            cv.line(img, (x, y - 16), (x, y), (33, 32, 31), 6)
            stream.write(img.tobytes())
    return {
        "fps": 20,
        "template": [199, 227, 250, 278],
        "roi": [70, 177, 855, 325],
        "cad": {
            "landmarks": [{"xy_mm": [x, y], "pixel": list(xy(x, y))} for x, y in landmarks],
            "expected_delta_mm": [110, 0],
            "start_marker_mm": [40, 60],
            "same_revision": True,
            "tolerance_mm": 1.5,
            "samples": 56,
        },
    }


async def register(call, path, kind):
    with path.open("rb") as src:
        digest = hashlib.file_digest(src, "sha256").hexdigest()
    descriptor = {"size": path.stat().st_size, "format": kind, "sha256": digest}
    status = await call("artifact_register", descriptor)
    with path.open("rb") as src:
        while not status["complete"]:
            offset = status["next_offset"]
            src.seek(offset)
            chunk = src.read(45 * 1024)
            if not chunk:
                raise ValueError("Unexpected end of upload")
            status = await call(
                "artifact_register",
                descriptor | {"offset": offset, "data_base64": base64.b64encode(chunk).decode()},
            )
    return descriptor


async def run(work, output, exe):
    async with workspace(
        work, exe, env=None if exe else {"PYTHONPATH": os.getenv("PYTHONPATH", "")}
    ) as call:
        for blocked in [True, False]:
            folder = output / ("blocked" if blocked else "relieved")
            request = generate(folder, blocked)
            step = await register(call, folder / "slide.step", "step")
            tree = await call("cad_import", step)
            keys = {p["names"][-1]: p["id"] for p in tree["items"]}
            request["cad"].update(
                source=step["sha256"],
                moving=keys["slide"],
                obstacles=[keys["stop"], keys["rail_top"], keys["rail_bottom"]],
            )
            request["clip"] = await register(call, folder / "bench.mp4", "video")
            (folder / "request.json").write_text(json.dumps(request, indent=2))
            result = await call("video_track", request)
            cad = result["summary"]["cad"]
            print(
                folder.name,
                cad["state"],
                cad.get("observed_mm"),
                cad.get("first_planned_overlap"),
                flush=True,
            )
            if (
                abs(cad["observed_mm"] - (80 if blocked else 110)) > 0.5
                or bool(cad["first_planned_overlap"]) != blocked
            ):
                raise ValueError("Benchmark failed")
            movie = await call("video_replay", {"handle": result["handle"]})
            for name in [
                "travel.json",
                "diagnosis.json",
                "observed.step",
                "intended.step",
                "annotated.mp4",
            ]:
                package = movie if name == "annotated.mp4" else result
                (folder / name).write_bytes(
                    await read(call, package["handle"], name, package["sha256"][name])
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--exe")
    args = parser.parse_args()
    asyncio.run(run(args.workspace.resolve(), args.output.resolve(), args.exe))
