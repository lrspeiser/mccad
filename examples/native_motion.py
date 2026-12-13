"""Run real swept clearance checks through MCP on an editable sensor guard."""

import argparse
import asyncio
import json
from pathlib import Path

from examples.native_mates import PROJECT, drive, fixture
from examples.project_transfer import workspace


async def replay(out, executable=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")
    async with workspace(out, str(executable) if executable else None) as call:

        async def accept(trial):
            return await call(
                "change_commit",
                {
                    "project": PROJECT,
                    "preview": trial["handle"],
                    "revision": trial["revision"],
                },
            )

        async def preview(key, base, *operations):
            return await call(
                "assembly_mate_plan",
                {
                    "project": PROJECT,
                    "base": base,
                    "key": key,
                    "operations": list(operations),
                },
            )

        start = await call(
            "assembly_mate_plan", {"project": PROJECT, "key": "original", "source": fixture()}
        )
        baseline = (await accept(start))["revision"]
        static_end = await preview(
            "endpoint", baseline, drive("guard_hinge", angle=90), drive("sensor_slide", axial=7)
        )
        assert start["can_commit"] and static_end["can_commit"]

        case = {
            "project": PROJECT,
            "revision": baseline,
            "times_s": [0, 2],
            "tracks": [
                {"mate": "guard_hinge", "axis": "angle", "values": [0, 90]},
                {"mate": "sensor_slide", "axis": "axial", "values": [2, 7]},
            ],
        }
        plan = await call("motion_case_plan", case)
        blocked = await call("motion_run", case)
        assert blocked["native_motion"]["status"] == "blocked"
        repair = await preview(
            "relocate-stop",
            baseline,
            {
                "op": "assembly.connector.set",
                "part": "base",
                "id": "stop_mount",
                "value": {"origin": [46, 38, 7]},
            },
        )
        revision = (await accept(repair))["revision"]
        repaired_case = case | {"revision": revision}
        clear = await call("motion_run", repaired_case)
        assert clear["native_motion"]["status"] == "clear"
        limited = await call("motion_run", repaired_case | {"query_budget": 1})
        assert limited["native_motion"]["status"] == "unresolved"
        head = await call("revision_read", {"project": PROJECT})
        assert head["revision"] == revision
    records = {
        "start": start,
        "static_end": static_end,
        "plan": plan,
        "blocked": blocked,
        "repair": repair,
        "clear": clear,
        "limited": limited,
    }
    for record in records.values():
        record.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(records, indent=2) + "\n")
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    args = parser.parse_args()
    print(
        asyncio.run(replay(args.workspace.resolve(), args.app_executable))["clear"]["native_motion"]
    )
