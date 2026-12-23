"""Download the fleet evidence over MCP. Do not publish workspace receipts or robot CAD."""

import argparse
import asyncio
import base64
import csv
import hashlib
import io
import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from examples.project_transfer import workspace


def table(rows):
    base = [
        "id",
        "host",
        "donor",
        "shift_mm",
        "lift_mm",
        "width_mm",
        "height_mm",
        "span_mm",
        "mass_kg",
        "roller_bottom_mm",
        "floor_mm",
        "front_mm",
        "pickup_x_mm",
        "box_pairs",
        "tip_limit_mps2",
    ]
    beam = ["rail_mass_kg", "stress_mpa", "yield_factor", "tip_mm", "goodman_mpa", "miner_damage"]
    field = ["state", "scored", "collected", "coral_points", "time_s"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([*base, *beam, *field, "failures"])
    for row in rows:
        writer.writerow(
            [
                *(row.get(k) for k in base),
                *(row["beam"].get(k) for k in beam),
                *(row.get("field", {}).get(k) for k in field),
                ", ".join(row["failures"]),
            ]
        )
    return buf.getvalue().encode()


async def read(call, handle, name, digest):
    buf = bytearray()
    while True:
        result = await call(
            "artifact_read", {"handle": handle, "name": name, "offset": len(buf), "limit": 65536}
        )
        buf.extend(base64.b64decode(result["base64"], validate=True))
        if result["next_offset"] is None:
            break
        if not buf or result["next_offset"] != len(buf):
            raise ValueError("Inconsistent artifact offset")
    if hashlib.sha256(buf).hexdigest() != digest:
        raise ValueError(f"Unexpected digest for {name}")
    return bytes(buf)


async def report(out, exe, destination):
    receipt = json.loads((out / "study-receipt.json").read_bytes())
    files = {}
    async with workspace(out, exe) as call:
        for name, digest in receipt["sha256"].items():
            files[name] = await read(call, receipt["handle"], name, digest)
        study = json.loads(files["study.json"])
        rows = json.loads(files["candidates.json"])
        if len(rows) != study["count"]:
            raise ValueError("Incomplete candidate list")
        files["candidates.csv"] = table(rows)
        for parent in study["parents"]:
            files[parent["host"] + "-systems.json"] = (
                out / (parent["host"] + "-systems.json")
            ).read_bytes()
        for row in study["finalists"]:
            key = row["id"]
            path = out / (key + "-receipt.json")
            if not path.exists():
                continue
            export = json.loads(path.read_bytes())
            for name in (
                "inputs.json",
                "candidate.json",
                "design-checks.json",
                "export.json",
                "provenance.json",
            ):
                data = await read(call, export["handle"], name, export["sha256"][name])
                if name == "inputs.json" and data != files[name]:
                    raise ValueError("Export inputs differ from study")
                if name == "candidate.json" and json.loads(data) != row:
                    raise ValueError("Export differs from finalist")
                files[key + "/" + name] = data
    files["README.txt"] = (
        b"Start with study.json for the parents, transfer candidates, limitations and collision evidence.\n"
        b"Filter candidates.csv on empty failures to see what passed the initial screen.\n"
        b"Width, height and span refer to a pair of proposed support rails. Empty field cells mean no route was run.\n"
        b"The field and alternate files contain the route, inputs and events for the two pickup strategies.\n"
        b"Estimates use assumed loads and mechanisms. No mounting or handoff was validated.\n"
        b"Replay guide at https://github.com/lrspeiser/outpace/blob/mccad-workspace-cost/docs/reefscape.md\n"
    )
    with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            if not re.fullmatch(r"(?:swap-[0-9]+-[0-9]+/)?[a-zA-Z0-9_-]+\.[a-z0-9]+", name):
                raise ValueError("Unexpected artifact name")
            archive.writestr(name, data)
    print(f"Saved {len(rows)} designs and {len(files)} files to {destination}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("workspace", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--exe")
    args = cli.parse_args()
    asyncio.run(report(args.workspace.resolve(), args.exe, args.output))
