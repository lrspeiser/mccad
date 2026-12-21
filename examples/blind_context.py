"""Optional local replay against the supplied 971 STEP. The model seats never see this file."""

import argparse
import asyncio
from pathlib import Path

from examples.blind_integrate import read
from examples.blind_seat import client, dump, fetch, register_file

SOURCE = "b84943ea2ab40927f759cea914361e7311c412dcc257de2fee8204ab2021cb51"


async def replay(root, app, robot, export=False):
    async with client(app, root / "core") as call:
        await fetch(call, read(root / "first.json")["handle"], "assembly.step", root / "first.step")
    work = root / "robot"
    async with client(app, work) as call:
        original = await register_file(call, robot, "step")
        if original["sha256"] != SOURCE:
            raise ValueError("These world coordinates require the original 971 championship STEP.")
        baseline = await call("cad_import", **original, limit=1)
        dump(work / "import.json", baseline["summary"])
        for stage in ("first", "merged"):
            req = await register_file(call, root / (stage + ".step"), "step")
            donor = await call("cad_import", **req, limit=100)
            assert donor["summary"]["occurrences"] == 11
            full = stage == "merged" and export
            study = await call(
                "assembly_edit",
                source=SOURCE,
                operations=[{"op": "insert", "donor": req["sha256"], "name": "Rear service rail"}],
                preview=not full,
            )
            summary = study["summary"]
            dump(work / (stage + ".json"), summary)
            print(
                stage,
                summary["occurrences"],
                "occurrences,",
                len(summary["fit"]["overlaps"]),
                "overlapping pairs",
                flush=True,
            )
            if full:
                await fetch(call, study["handle"], "reopened.json", work / "readback.json")
                await fetch(call, study["handle"], "assembly.step", work / "review.step")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("app")
    parser.add_argument("robot", type=Path)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    asyncio.run(replay(args.root.resolve(), args.app, args.robot, args.export))
