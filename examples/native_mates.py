"""Build and fit-check a sensor guard with a nested hinge and slider via MCP."""

import argparse
import asyncio
import json
import os
from pathlib import Path

from examples.project_transfer import workspace

PROJECT = "sensor-guard"
RAIL = [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]
QUARTER_TURN = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]


def fixture():
    def part(body, **connectors):
        return {"body": body, "density_kg_m3": 2700, "connectors": connectors}

    def box(origin, size):
        return {"op": "box", "origin": origin, "size": size}

    def link(a, x, b, y, joint, check=False):
        return {
            "parent": {"occurrence": a, "connector": x},
            "child": {"occurrence": b, "connector": y},
            "joint": joint,
            "check_only": check,
        }

    at_origin = {"origin": [0, 0, 0]}
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": {
                "base_stock": box([0, 0, 0], [36, 30, 5]),
                "arm_stock": box([0, -3, 0], [34, 6, 4]),
                "head_stock": box([0, -2, 0], [8, 4, 3]),
                "stop_stock": box([0, 0, 0], [12, 10, 4]),
            },
            "parts": {
                "base": part(
                    "base_stock",
                    pivot={"origin": [12, 15, 7]},
                    stop_mount={"origin": [29, 29, 7]},
                    wrong_stop={"origin": [30, 29, 7]},
                ),
                "arm": part(
                    "arm_stock", pin=at_origin, rail={"origin": [22, 0, 4.5], "rotation": RAIL}
                ),
                "head": part("head_stock", dock={"origin": [0, 0, 0], "rotation": RAIL}),
                "stop": part("stop_stock", mount=at_origin),
            },
            "frames": {
                "carrier": {"origin": [2, 0, 1], "rotation": QUARTER_TURN},
                "pod": {"origin": [6, -3, 0], "parent": "carrier"},
            },
            "occurrences": {
                "base": {"part": "base", "origin": [0, 0, 0]},
                "arm": {"part": "arm", "origin": [0, 0, 0], "frame": "carrier"},
                "head": {"part": "head", "origin": [0, 0, 0], "frame": "pod"},
                "stop": {"part": "stop", "origin": [0, 0, 0]},
            },
            "mates": {
                "guard_hinge": link(
                    "base",
                    "pivot",
                    "arm",
                    "pin",
                    {
                        "kind": "hinge",
                        "angle": {"value": 0, "limits": [0, 110]},
                    },
                ),
                "sensor_slide": link(
                    "arm",
                    "rail",
                    "head",
                    "dock",
                    {
                        "kind": "slider",
                        "axial": {"value": 2, "limits": [0, 8]},
                    },
                ),
                "fixed_stop": link("base", "stop_mount", "stop", "mount", {"kind": "fixed"}),
                "stop_witness": link(
                    "base", "stop_mount", "stop", "mount", {"kind": "fixed"}, True
                ),
            },
        },
    }


def drive(name, **coordinates):
    return {"op": "assembly.mate.drive", "id": name, "values": coordinates}


async def run(out, executable=None):
    out = out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")
    async with workspace(out, executable) as call:

        async def approve(trial):
            return await call(
                "change_commit",
                {
                    "project": PROJECT,
                    "preview": trial["handle"],
                    "revision": trial["revision"],
                },
            )

        source = fixture()
        start = {"project": PROJECT, "key": "initial", "source": source}
        placement = await call("assembly_solve", start)
        closed = await call("assembly_mate_plan", start)
        baseline = (await approve(closed))["revision"]

        async def propose(key, *ops, tool="assembly_mate_plan"):
            return await call(
                tool, {"project": PROJECT, "base": baseline, "key": key, "operations": list(ops)}
            )

        incorrect = source["graph"]["mates"]["stop_witness"]
        contradictory = await propose(
            "check",
            {
                "op": "assembly.mate.set",
                "id": "stop_witness",
                "value": incorrect | {"parent": {"occurrence": "base", "connector": "wrong_stop"}},
            },
            tool="assembly_solve",
        )
        assert contradictory["code"] == "MATE_CONTRADICTION"
        limited = await propose("limit", drive("guard_hinge", angle=120), tool="assembly_solve")
        assert limited["code"] == "JOINT_LIMIT"
        clash = await propose("mid-sweep", drive("guard_hinge", angle=45))
        assert not clash["can_commit"] and clash["issues"][0]["code"] == "SOLID_INTERFERENCE"
        try:
            await approve(clash)
        except RuntimeError as exc:
            if "SOLID_INTERFERENCE" not in str(exc):
                raise
        else:
            raise RuntimeError("Clashing pose was accepted")

        def option(key, stop, angle, extension):
            return propose(
                key,
                {
                    "op": "assembly.connector.set",
                    "part": "base",
                    "id": "stop_mount",
                    "value": {"origin": stop},
                },
                drive("guard_hinge", angle=angle),
                drive("sensor_slide", axial=extension),
            )

        first = await option("quarter-turn", [46, 38, 7], 90, 7)
        second = await option("second-stop", [43, 44, 7], 105, 5)
        assert first["can_commit"] and second["can_commit"]
        selected = await approve(first)
        midway = await call(
            "assembly_mate_plan",
            {
                "project": PROJECT,
                "base": selected["revision"],
                "key": "recheck-midway",
                "operations": [drive("guard_hinge", angle=45)],
            },
        )
        assert midway["can_commit"]
        final = await call(
            "assembly_check_fit",
            {
                "project": PROJECT,
                "revision": selected["revision"],
                "pairs": [
                    {"first": "arm", "second": "stop", "minimum_mm": 10},
                    {"first": "arm", "second": "head", "minimum_mm": 0.4},
                ],
            },
        )
        assembly = await call(
            "assembly_tree", {"project": PROJECT, "revision": selected["revision"]}
        )

    trace = {
        "placement": placement,
        "closed": closed,
        "contradictory": contradictory,
        "limit": limited,
        "clash": clash,
        "chosen": first,
        "other": second,
        "repaired_midway": midway,
        "final": final,
        "assembly": assembly,
    }
    for event in trace.values():
        event.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    args = parser.parse_args()
    executable = os.fspath(args.app_executable.resolve()) if args.app_executable else None
    print(asyncio.run(run(args.workspace, executable))["final"]["revision"])
