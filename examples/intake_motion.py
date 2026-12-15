"""Explicit hinge assumptions for the two released 2025 STEP assemblies."""

import argparse
import asyncio
import json
from pathlib import Path

from examples.project_transfer import workspace
from examples.reefscape_report import read


def request(handle, index, deploy=None):
    key = ["parent-fiddler", "parent-bearracuda", "swap-1-954", "swap-2-145"][index]
    a = index in (0, 3)
    host = index in (0, 2)
    hinge = (
        {
            "axis": ["1.2.32:0", "1.2.65:0"],
            "moving": [
                "1.2.106",
                "1.2.53:0",
                *[f"1.2.{j}:0" for j in (2, 5, 18, 20, 26, 27, 30, 33, 35, 80, 108)],
            ],
            "rocker": {
                "axis": ["1.2.106.12:0", "1.2.106.40:0"],
                "moving": [
                    f"1.2.106.{j}:0"
                    for j in [2, 3, 7, 8, 9, 10, 13, 19, 24, 26, 28, 29, 31, 32, 35, 41, 53, 57, 61]
                ],
                "angles_deg": list(range(0, 22, 2)),
            },
            "stow_deg": 102,
            "deploy_deg": -20,
            "lower": "1.2.106.37:0",
            "upper": "1.2.106.7:0",
            "lower_core_radius_mm": 15.875,
            "upper_core_radius_mm": 15.875,
            "lower_radius_mm": 15.875,
            "upper_radius_mm": 63.5,
            "compliant": [f"1.2.106.{j}:0" for j in (2, 24, 26, 29, 35, 57)],
            "exit_xz_mm": [445, 235],
        }
        if a
        else {
            "axis": ["1.6.22:0", "1.6.23:0"],
            "moving": [
                "1.3",
                "1.6.103:0",
                "1.6.104:0",
                *[f"1.6.{j}:0" for j in [20, 21, 22, 23, 31, 32, *range(51, 63)]],
            ],
            "stow_deg": 76,
            "deploy_deg": 0,
            "lower": "1.3.21:0",
            "upper": "1.3.105:0",
            "lower_core_radius_mm": 7.35,
            "upper_core_radius_mm": 19.05,
            "lower_radius_mm": 10.51,
            "upper_radius_mm": 25.4,
            "compliant": [f"1.3.{j}:0" for j in [21, 52, 55, 58, 61, 64, 67, 70, *range(109, 119)]],
            "exit_xz_mm": [419, 208],
        }
    )
    if deploy is not None:
        hinge["deploy_deg"] = deploy
    hinge["angle_offsets"] = list(range(-10, 11))
    receiver = (
        {
            "receiver_ref": "1.3.5.122:0",
            "receiver_moving_group": "1.3.5",
            "receiver_datum_xz_mm": [-814.3, 1904.8],
            "receiver_direction_deg": 167,
            "receiver_xz_mm": [414, 251],
        }
        if host
        else {"receiver_ref": "1.9.150:0", "receiver_xz_mm": [335, 220]}
    )
    return {
        "study": handle,
        "candidate": key,
        "hinge": hinge,
        "mounts": bridges(index),
        "source_pairs": [["1.2.53:0", "1.2.106.49:0"]] if a else [],
        **receiver,
    }


def bridges(index):
    if index == 2:
        return [
            {
                "frame": "1.4.58:0" if s == 1 else "1.4.64:0",
                "flange": "1.6.98:0" if s == 1 else "1.6.97:0",
                "frame_xy": [[x, 355.7 if s == 1 else -355.5] for x in [203.2, 228.6]],
                "flange_xy": [[x, s * 317.5] for x in [292.13, 317.53]],
                "rise_mm": 7.9375,
                "replaces": (
                    ["1.4.141.1.1.13.2:0", "1.4.141.1.1.13.8:0"]
                    if s == 1
                    else ["1.4.143.1.1.10.9:0", "1.4.143.1.1.10.16:0"]
                ),
                "jog_x_mm": 473,
                "link_z_mm": 166,
            }
            for s in [1, -1]
        ]
    if index == 3:
        return [
            {
                "frame": "1.1.539:0" if s == 1 else "1.1.541:0",
                "flange": "1.2.8:0" if s == 1 else "1.2.79:0",
                "frame_xy": [[x, s * 317.5] for x in [177.83, 203.23]],
                "flange_xy": [[x, 362.05 if s == 1 else -355.5] for x in [304.8, 330.2]],
                "jog_x_mm": 441,
                "tower_forward": True,
                "bar_mm": 14,
                "link_z_mm": 222,
                "rise_mm": 4.7625,
            }
            for s in [1, -1]
        ]
    return []


CASES = {
    "971": (0, None),
    "2046": (1, None),
    "971-2046": (2, None),
    "2046-971": (3, None),
    "shallow": (0, -16),
    "short": (0, -23),
    "lower": (2, -8),
    "limit": (2, -7),
    "refined": (0, -23),
    "remount": (2, -3),
}


def case(handle, name):
    args = request(handle, *CASES[name])
    if name in ("short", "refined"):
        args["hinge"]["stow_deg"] = 86
    if name == "remount":
        args["candidate"] = "swap-1-490"
        for bracket in args["mounts"]:
            bracket["jog_x_mm"] = 553
    if name in ("limit", "refined", "remount"):
        args["step_deg"] = 1
    return args


async def study(out, exe, names, steps, compare):
    source = json.loads((out / "study-receipt.json").read_text())["handle"]
    async with workspace(out, exe) as call:
        for name in names:
            print("Running", name, flush=True)
            result = await call("robot_articulate", case(source, name))
            (out / f"motion-{name}.json").write_text(json.dumps(result))
            data = json.loads(
                await read(call, result["handle"], "summary.json", result["sha256"]["summary.json"])
            )
            if data != result["summary"]:
                raise ValueError("Receipt mismatch")
            print(name, result["run"], data["blockers"], flush=True)
        for name in steps:
            r = json.loads((out / f"motion-{name}.json").read_text())
            step = await call(
                "robot_motion_pose",
                {"handle": r["handle"], "frame": r["summary"]["frame"], "format": "step"},
            )
            (out / f"deployed-{name}.json").write_text(json.dumps(step))
            print(name, step["run"], step["summary"]["verified_poses"], flush=True)
        if compare:
            handles = [
                json.loads((out / f"motion-{name}.json").read_text())["handle"] for name in compare
            ]
            result = await call("robot_motion_compare", {"handles": handles})
            (out / "motion-comparison.json").write_text(json.dumps(result, indent=2))
            for row in result["results"]:
                print(
                    row["candidate"],
                    row["stop_deg"],
                    row["adjusted"]["scored"],
                    row["conditional"]["scored"],
                )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("workspace", type=Path)
    cli.add_argument("--exe")
    options = list(CASES)
    cli.add_argument("--run", choices=options, nargs="+", default=[])
    cli.add_argument("--step", choices=options, nargs="+", default=[])
    cli.add_argument("--compare", choices=options, nargs="+", default=[])
    a = cli.parse_args()
    if not (a.run or a.step or a.compare):
        a.run = a.compare = options
    asyncio.run(study(a.workspace.resolve(), a.exe, a.run, a.step, a.compare))
