"""Independent, discrete joint sweeps of the reopened final candidate. No dynamic loads."""

import json
import math
import sys
from pathlib import Path

from .native_motion_worker import sampler
from .solids import collisions, location
from .travel_check import reopen


def samples(c):
    if "limits" in c:
        lo, hi = c["limits"]
        points = [lo + (hi - lo) * i / 6 for i in range(1, 6)] + [lo, hi]
    elif c["unit"] == "deg":
        points = [c["value"] + 45 * i for i in range(1, 8)]
    else:
        return []
    return sorted({x for x in points if abs(x - c["value"]) > 1e-8})


def descendants(joints, child):
    moving = {child}
    while True:
        more = {
            j["child"] for j in joints.values() if not j["check_only"] and j["parent"] in moving
        }
        if more <= moving:
            return moving
        moving.update(more)


def check(root):
    plan = json.loads((root / "plan.json").read_text())
    parts, _ = reopen(root, plan)
    rules = root / "clearances.json"
    pairs = json.loads(rules.read_text()) if rules.exists() else []
    gaps = {}

    def measure(objects, at):
        for pair in pairs:
            a, b = pair["first"], pair["second"]
            if a not in objects or b not in objects:
                raise ValueError(f"Missing clearance reference {a} or {b}")
            distance = float(objects[a].distance(objects[b]))
            if not math.isfinite(distance):
                raise ValueError(f"Cannot measure {a} to {b}")
            if (a, b) not in gaps or distance < gaps[a, b]["distance_mm"]:
                gaps[a, b] = dict(
                    pair, distance_mm=distance, at=at, passed=distance + 1e-7 >= pair["minimum_mm"]
                )

    if pairs:
        measure(
            {
                k: parts[o["part"]].moved(location(plan["placements"][k]))
                for k, o in plan["model"]["occurrences"].items()
            },
            "at rest",
        )
    model = plan["model"]
    if not model.get("mates") and not plan.get("kinematics"):
        return {
            "count": 0,
            "clearances": list(gaps.values()),
            "checks": ["No joint definitions. Static fit only."],
            "skipped": [],
        }
    joints = plan.get("kinematics", {}).get("joints")
    if not joints and model.get("mates"):
        raise ValueError("Missing joint solution for an assembly with declared mates")
    checks = []
    skipped = []
    count = 0
    with sampler(model) as solve:
        for name, j in joints.items():
            if j["check_only"]:
                continue
            for c in j["coordinates"]:
                points = samples(c)
                if not points or count + len(points) > 84:
                    skipped.append(name + " " + c["axis"])
                    continue
                moving = descendants(joints, j["child"])
                for x in points:
                    poses = solve({name: {c["axis"]: x}})
                    objects = {
                        k: parts[o["part"]].moved(location(poses[k]))
                        for k, o in model["occurrences"].items()
                    }
                    hits = collisions(objects, moving=moving)
                    measure(objects, f"{name} · {c['axis']} {x:g} {c['unit']}")
                    count += 1
                    if hits:
                        return {
                            "count": count,
                            "collision": hits[0],
                            "at": f"{name} · {c['axis']} {x:g} {c['unit']}",
                        }
                scope = (
                    f"{min(points + [c['value']]):g}–{max(points + [c['value']]):g} {c['unit']}"
                    if "limits" in c
                    else "45° steps around one turn"
                )
                checks.append(
                    f"{name.replace('_', ' ').capitalize()} · {scope} · {len(points)} poses"
                )
    return {"count": count, "checks": checks, "skipped": skipped, "clearances": list(gaps.values())}


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1]))))
