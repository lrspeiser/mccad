"""Distinguish incorrect placement from a harmless rotation of a symmetric object."""

import json
from pathlib import Path

import numpy as np
from measure import assembly, read


def indexed(rows, k):
    out = {}
    counts = {}
    for row in rows:
        pid = row["part_id"]
        counts[pid] = counts.get(pid, 0) + 1
        out[f"{pid}_i{counts[pid]}"] = np.array(row[k])
    return out


def diagnostic(run, case):
    from mccad.solids import location

    grade = read(run / "evaluation/grade.json")["asm_v1_detail"]
    outputs = run / read(run / "result.json")["answer"]
    t = grade["frame"]
    R = np.array(grade["alignment"]["R"])
    shift = np.array(t["centre_reference"]) - R @ np.array(t["centre_submission"])
    transform = location({"rotation": R.tolist(), "origin": shift.tolist()})
    geo = read(run / "geometry.json")
    ref = indexed(read(case / "gt/instances.json")["instances"], "T")
    cand = indexed(read(outputs / "submission/assembly/instances.json"), "transform")
    refs = assembly(case, True)
    cands = assembly(outputs, False)
    rows = []
    for pair in geo["offsets"]:
        a, b = pair["ref"], pair["model"]
        rot = R @ cand[b][:3, :3] @ ref[a][:3, :3].T
        angle = np.rad2deg(np.arccos(np.clip((np.trace(rot) - 1) / 2, -1, 1)))
        row = {**pair, "angle": round(float(angle), 5)}
        if angle > 0.001 or row["mm"] > 0.0005:
            x = refs[a]
            y = cands[b].moved(transform)
            from surface import mesh, mismatch

            mx, my = mesh(x, True), mesh(y, True)
            row["gap"] = max(mismatch(x, y, mx, my, 3)["gap"], mismatch(y, x, my, mx, 3)["gap"])
        else:
            row["gap"] = row["mm"]
        rows.append(row)
    (run / "orientation.json").write_text(json.dumps(rows, indent=2))
    print(
        run,
        "centers",
        max(r["mm"] for r in rows),
        "rotated",
        sum(r["angle"] > 0.001 for r in rows),
        "mismatches",
        [(r["model"], r["mm"], r["angle"], r.get("gap")) for r in rows if r["gap"] > 0.01],
        flush=True,
    )


if __name__ == "__main__":
    import sys

    for g in sorted(Path("runs").glob("T2*/*/geometry.json")):
        if sys.argv[1:] and g.parents[1].name not in sys.argv[1:]:
            continue
        if g.parent.name == "reference" or (g.parent / "orientation.json").exists():
            continue
        diagnostic(g.parent, Path("public/task2/cases") / g.parents[1].name[3:])
