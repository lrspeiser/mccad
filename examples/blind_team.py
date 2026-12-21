"""Pre-register the experiment and run private Outpace conversations simultaneously."""

import asyncio
import hashlib
import json
import shutil
import sys
import time
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from examples.blind_seat import dump, log, prepare

ASSIGNMENTS = [
    (
        "Drive pickup",
        "Minimize the sensor cable to the left wheel module near X=-308. Prefer a light, compact mount.",
        -308,
        [-331, -209],
        50,
    ),
    (
        "Bumper switch",
        "Place a stiff, easy-to-reach test block for the left bumper switch near X=-270. Keep it within the permitted service zone.",
        -270,
        [-316, -173],
        48,
    ),
    (
        "Left shooter",
        "Keep the left shooter diagnostic connection aligned with the turret axis at X=-210. Leave enough width for handling.",
        -210,
        [-276, -125],
        54,
    ),
    (
        "Hopper sensor",
        "Center the detector on the sight line at X=-40 for reliable readings. Save mass where possible.",
        -40,
        [-158, 35],
        50,
    ),
    (
        "Camera",
        "Keep the calibration mount on the optical centerline X=0. Favor stiffness and repeatability.",
        0,
        [-115, 115],
        60,
    ),
    (
        "Power monitor",
        "Minimize the lead run to the power panel at X=0. Allow space to probe the terminals.",
        0,
        [-124, 124],
        54,
    ),
    (
        "Status light",
        "Maximize visibility from directly behind the chassis. Aim for its centerline X=0. Keep the mount light.",
        0,
        [-150, 170],
        46,
    ),
    (
        "Right shooter",
        "Align a test plug near the right turret at X=210 for a short service harness. Provide hand access.",
        210,
        [102, 255],
        54,
    ),
    (
        "Intake test",
        "Place a roller test switch near X=230 for reach from the right side. Use compact hardware.",
        230,
        [139, 303],
        48,
    ),
    (
        "Odometry",
        "Keep the calibration pickup aligned to the right wheel module near X=308. Prefer low mass.",
        308,
        [210, 331],
        50,
    ),
]


def register(root):
    base = json.loads((root / "core/base.json").read_text())["revision"]
    profiles = []
    for i, (label, goal, target, zone, w) in enumerate(ASSIGNMENTS, 1):
        name = f"d{i:02d}"
        path = root / name
        path.mkdir()
        job = {
            "base": base,
            "id": name,
            "label": label,
            "goal": goal,
            "target": target,
            "limits": {"center_x": zone, "width": [w, w + 8], "depth": [32, 48], "height": [8, 20]},
        }
        dump(path / "assignment.json", job)
        profiles.append(job)
        shutil.copyfile(root / "core/rail.mccad", path / "rail.mccad")
    dump(
        root / "plan.json",
        {
            "created": time.time(),
            "jobs": profiles,
            "clearance_mm": 8,
            "resolution": "Freeze chosen sizes. Move along X as little as possible, preserving order, centers within private ranges, 4 mm end margins and 8 mm between blocks. Ties by ID. Review only.",
        },
    )
    print("Frozen plan", hashlib.sha256((root / "plan.json").read_bytes()).hexdigest(), flush=True)


async def run(root, app, mode):
    if mode not in ("feedback", "start", "setup"):
        raise ValueError("Expected setup, start or feedback")
    paths = sorted(root.glob("d[0-9][0-9]"))
    if mode == "feedback":
        from examples.blind_integrate import coordinate, read, unseal

        _, blocks, ranges = unseal(root)
        new = {b["id"]: b["x"] for b in coordinate(blocks, ranges)}
        seats = []
        for p in paths:
            old = read(p / "sealed.json")["block"]
            if old["x"] == new[p.name]:
                continue
            out = root / "feedback" / p.name
            out.mkdir(parents=True, exist_ok=True)
            assignment = read(p / "assignment.json")
            dump(
                out / "assignment.json",
                {
                    "goal": assignment["goal"],
                    "limits": assignment["limits"],
                    "original": old,
                    "proposed_x": new[p.name],
                },
            )
            seats.append(out)
        paths = seats
        if not paths:
            return
        root = root / "feedback"
    else:
        assert len(paths) == 10

    async def prep(p):
        if not (p / "pinned.json").exists():
            await prepare(p, app)
        print(p.name, "ready", flush=True)

    if mode == "setup":
        await asyncio.gather(*(prep(p) for p in paths))
        return

    async def talk(path):
        if (path / "sealed.json").exists():
            return
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "examples.blind_seat", "chat", str(path), app],
            env={
                "OUTPACE_COMPONENT_CACHE": str(
                    Path.home() / "Library/Application Support/McCAD/Components"
                )
            },
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as sess:
            await sess.initialize()
            result = await sess.call_tool(
                "send_assignment", {}, read_timeout_seconds=timedelta(minutes=9)
            )
            print(
                path.name,
                "submitted" if (path / "sealed.json").exists() else "error",
                str(result.content[0].text)[:95] if result.isError else "",
                flush=True,
            )

    assert mode == "feedback" or all((p / "pinned.json").exists() for p in paths)
    if (root / "events.jsonl").exists():
        raise ValueError("A wave is already recorded. Use a fresh experiment directory.")
    log(root, "wave")
    res = await asyncio.gather(*(talk(p) for p in paths), return_exceptions=True)
    for e in res:
        if e:
            print(type(e).__name__, str(e)[:110])
    if not all((p / "sealed.json").exists() for p in paths):
        raise ValueError("Unsubmitted work. See private session logs")
    log(root, "all-sealed")


if __name__ == "__main__":
    dest = Path(sys.argv[2]).resolve()
    if sys.argv[1] == "register":
        register(dest)
    else:
        asyncio.run(run(dest, sys.argv[3], sys.argv[1]))
