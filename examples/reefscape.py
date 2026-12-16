"""2025 CAD exercise. Supply both teams' installed STEP digests in the MCP workspace."""

import argparse
import asyncio
import json
from pathlib import Path

from examples.project_transfer import workspace

FIDDLER = "d3b766c7dd66b98dac98d6c00ccf9b5139af206d7debbf378d2da04e9148de50"
BEAR = "6d91fdee88b026043e1384b2092979c6cc22111483fbfc5b9e651119adeeb3d8"


def request():
    # Same assumed release placement on both hosts. No claim of real cycle times.
    return {
        "robots": [
            {
                "id": "fiddler",
                "source": FIDDLER,
                "ground_center_mm": [0.65, -5.1, -44.45],
                "ignore": ["1.4.87:0", "1.4.127:0"],
                "pickup": "1.2.106.37:0",
                "retained_kg": 50,
                "module_kg": 5,
                "wheelbase_mm": 609.6,
                "track_mm": 609.6,
                "release_x_m": 1.15,
                "release_z_m": 0.68,
            },
            {
                "id": "bearracuda",
                "source": BEAR,
                "ground_center_mm": [-32.36, 4.2, 76.77],
                "forward": "+y",
                "up": "-z",
                "modules": ["1.3", "1.6"],
                "pickup": "1.3.21:0",
                "retained_kg": 50,
                "module_kg": 5,
                "wheelbase_mm": 527,
                "track_mm": 527,
                "release_x_m": 1.15,
                "release_z_m": 0.68,
            },
        ],
        "mission": {"max_width_mm": 950, "max_mass_kg": 60, "require_spice": True},
        "shift_mm": list(range(0, 321, 20)),
        "lift_mm": [0, 10, 20, 30, 40, 50],
        "rail_width_mm": [12, 20],
        "rail_height_mm": [6, 10, 14, 18, 22],
        "routine": {"pieces": [[7.38, 5.30], [7.38, 2.75]], "pickup_tolerance_m": 0.12},
    }


async def run(out, exe, export):
    args = request()
    async with workspace(out, exe) as call:
        for entry in args["robots"]:
            index = await call("robot_subsystems", {"source": entry["source"], "depth": 2})
            (out / (entry["id"] + "-systems.json")).write_text(json.dumps(index, indent=2))
            print(
                entry["id"],
                index["occurrences"],
                [(x["group"], x["role"]) for x in index["groups"]],
                flush=True,
            )
        report = await call("robot_hybrid_study", args)
        (out / "study-receipt.json").write_text(json.dumps(report, indent=2))
        print("Study", out / "v2" / report["run"], flush=True)
        for row in report["summary"]["finalists"]:
            print(row["id"], row["failures"], row.get("field"), flush=True)
            if export != "none":
                result = await call(
                    "robot_hybrid_export",
                    {"handle": report["handle"], "candidate": row["id"], "format": export},
                )
                (out / (row["id"] + "-receipt.json")).write_text(json.dumps(result, indent=2))
                print("Export", out / "v2" / result["run"], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("workspace", type=Path)
    cli.add_argument("--exe")
    cli.add_argument("--export", choices=["none", "step", "glb", "both"], default="glb")
    a = cli.parse_args()
    asyncio.run(run(a.workspace.resolve(), a.exe, a.export))
