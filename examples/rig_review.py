"""Two linked parts with automatic camera registration and deliberately incomplete synthetic logs."""

import argparse
import asyncio
import json
import math
import os
from pathlib import Path

import numpy as np

from examples.project_transfer import workspace
from examples.reefscape_report import read
from examples.video_carriage import register


def angle_at(t):
    moving = t - min(max(0, t - 2.1), 1.0)
    return -16 + 15 * moving, 33 - 12 * moving


def create(folder):
    import cadquery as cq
    import cv2 as cv

    from mccad.video_frames import writer

    folder.mkdir(exist_ok=True, parents=True)
    holes = [(12, 12), (302, 14), (305, 162), (17, 158), (73, 25), (257, 154), (222, 19)]
    base = cq.Solid.makeBox(320, 180, 5, (0, 0, -5))
    for x, y in holes:
        base = base.cut(cq.Solid.makeCylinder(3, 7, (x, y, -6)))
    assy = cq.Assembly(name="inspection linkage")
    assy.add(base, name="table")
    # Two plates in separate Z layers, joining at the shared end.
    defs = [("Carrier", 65, 97, 0), ("Follower", 162, 68, 10)]
    for name, x, length, z in defs:
        link = cq.Solid.makeBox(length + 16, 20, 8, (x - 8, 65, z))
        for u in [x, x + length]:
            link = link.cut(cq.Solid.makeCylinder(3, 10, (u, 75, z - 1)))
        assy.add(link, name=name)
    assy.export(str(folder / "mechanism.step"))
    colors = [["#f31217", "#00d030"], ["#1238f9", "#e708ec"]]

    def direction(a):
        return np.array([math.cos(math.radians(a)), math.sin(math.radians(a))])

    with writer(folder / "bench.mp4", 960, 600, 20) as stream:
        for i in range(120):
            t = i / 20
            shift = np.array([42 + 6 * math.sin(t), 548 + 4 * math.cos(t)])

            def pixel(p, shift=shift):
                return tuple(np.int32(np.round(np.array(p) * [2.72, -2.72] + shift)))

            frame = np.full((600, 960, 3), 245, np.uint8)
            cv.rectangle(frame, pixel([0, 180]), pixel([320, 0]), (218, 221, 220), -1)
            for h in holes:
                cv.circle(frame, pixel(h), 8, (25, 22, 21), -1, cv.LINE_AA)
            alpha, beta = angle_at(t)
            start = np.array([65.0, 75.0])
            for j, (_, _, length, _) in enumerate(defs):
                axis = direction(alpha if j == 0 else alpha + beta)
                normal = np.array([-axis[1], axis[0]])
                pts = [
                    pixel(start + axis * dx + normal * dy)
                    for dx, dy in [(-8, -10), (-8, 10), (length + 8, 10), (length + 8, -10)]
                ]
                cv.fillConvexPoly(
                    frame, np.int32(pts), [(145, 134, 117), (114, 162, 184)][j], cv.LINE_AA
                )
                for u in [0, length]:
                    cv.circle(frame, pixel(start + axis * u), 8, (105, 96, 95), -1, cv.LINE_AA)
                for k, u in enumerate([14, length - 14]):
                    if j == 1 and k == 1 and 84 <= i < 90:
                        continue
                    cv.circle(
                        frame,
                        pixel(start + axis * u),
                        11,
                        tuple(bytes.fromhex(colors[j][k][1:])[::-1]),
                        -1,
                        cv.LINE_AA,
                    )
                start += axis * length
            cv.putText(
                frame,
                "SYNTHETIC TEST    /    TWO-LINK FIXTURE",
                (40, 34),
                0,
                0.71,
                (114, 102, 94),
                2,
                cv.LINE_AA,
            )
            stream.write(frame.tobytes())
    return [
        {
            "name": name,
            "marks_mm": [[x + 14, 75], [x + length - 14, 75]],
            "markers": [{"rgb": c, "hue_tolerance_deg": 10} for c in colors[j]],
            "parent": None if not j else defs[0][0],
        }
        for j, (name, x, length, z) in enumerate(defs)
    ]


def signals():
    samples = []
    for i in range(121):
        t = i / 20
        if 4.75 < t < 5.25:
            continue
        slow = 2.1 <= t < 3.1
        samples.append(
            {
                "t": 90 + t * 1.001,
                "command": 15,
                "speed": 0 if slow else 15,
                "current_a": 7.5 if slow else 1.4,
            }
        )
    return {
        "channel": "Carrier",
        "ties": [{"log_s": 90.0, "video_s": 0.0}, {"log_s": 96.006, "video_s": 6.0}],
        "samples": samples,
        "active_min": 5,
        "slow_max": 2,
        "high_current_a": 5,
        "speed_unit": "deg/s",
        "provenance": "synthetic",
        "max_gap_s": 0.15,
    }


async def run(work, folder, exe, rig_only=False):
    async with workspace(
        work, exe, env=None if exe else {"PYTHONPATH": os.getenv("PYTHONPATH", "")}
    ) as call:
        bodies = create(folder)
        step = await register(call, folder / "mechanism.step", "step")
        tree = await call("cad_import", step)
        ids = {i["names"][-1]: i["id"] for i in tree["items"]}
        for b in bodies:
            b["moving"] = ids[b["name"]]
        clip = await register(call, folder / "bench.mp4", "video")
        cfg = {
            "clip": clip,
            "source": step["sha256"],
            "same_revision": True,
            "reference": ids["table"],
            "hole_radius_mm": 3,
            "bodies": bodies,
        }
        (folder / "request.json").write_text(json.dumps(cfg, indent=2))
        result = await call("video_rig", cfg)
        print(result["summary"], flush=True)

        async def download(reply, names):
            for name in names:
                if name in reply["sha256"]:
                    (folder / name).write_bytes(
                        await read(call, reply["handle"], name, reply["sha256"][name])
                    )

        await download(result, ["datums.json", "poses.json", "rig.mp4", "observed.step"])
        rows = json.loads((folder / "poses.json").read_bytes())
        errors = []
        for r in rows:
            a, b = angle_at(r["t"])
            for name, expected in [("Carrier", a), ("Follower", b)]:
                if name in r["bodies"]:
                    errors.append(abs(r["bodies"][name]["relative_deg"] - expected))
        if (
            not errors
            or max(errors) > 2
            or result["summary"]["tracked"] != {"Carrier": 120, "Follower": 114}
        ):
            raise ValueError("Unexpected link tracking")
        print("Peak angle error", max(errors), flush=True)
        if rig_only:
            return
        sig = signals()
        (folder / "log.json").write_text(json.dumps(sig, indent=2))
        reply = await call("video_signals", dict(handle=result["handle"], **sig))
        print(reply["summary"], flush=True)
        await download(reply, ["signals.mp4", "aligned.json", "review.json"])
        return result["summary"], reply["summary"]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("workspace", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--exe")
    p.add_argument("--rig-only", action="store_true")
    a = p.parse_args()
    asyncio.run(run(a.workspace.resolve(), a.output.resolve(), a.exe, a.rig_only))
