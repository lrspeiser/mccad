"""Recheck the ball sweep against the proposed cassette and imported robot."""

import argparse
import json
from itertools import product
from pathlib import Path

import cadquery as cq

from mccad.mixtape import BALL, WALL, removal, world
from mccad.packages import save
from mccad.solids import extents
from mccad.transfer_cassette import RAMP_X


def clear(cache, chosen, cassette):
    tree = json.loads((cache / "tree.json").read_text())
    draft = json.loads((cassette / "cassette-review.json").read_text())
    shapes = {}
    # Retain the modified window and lip and include the rest of the candidate
    # cassette, except the two intended ball support and traction surfaces.
    for folder in (chosen, cassette):
        for file in folder.glob("*.step"):
            label = file.stem
            if folder == chosen and label not in {"part-window", "part-window-return"}:
                continue
            if folder == cassette and label in {"cassette", "belt-envelope", "support-guide"}:
                continue
            part = cq.importers.importStep(str(file)).val()
            shapes[label] = (extents(part), part, part.isValid())
    radius = BALL / 2
    for row in tree["instances"]:
        if removal(row) or row["id"] == WALL:
            continue
        x, y, z, u, v, w = row["bounds"]
        if min(u, RAMP_X + 90) < max(x, -300) or y > 115 or v < -80 or w < 80 or z > 270:
            continue
        shapes[row["id"]] = (row["bounds"], None, tree["definitions"][row["ref"]]["valid"])
    by_id = {row["id"]: row for row in tree["instances"]}

    def line(y, z):
        first, second = (-211, y, z), (RAMP_X, y, z)
        path = cq.Edge.makeLine(first, second)
        cap = radius + 9
        nearest = None
        unresolved = []
        for key, (bounds, body, valid) in shapes.items():
            a, b, c, d, e, f = bounds
            if (
                a > second[0] + cap
                or d < first[0] - cap
                or b > y + cap
                or e < y - cap
                or c > z + cap
                or f < z - cap
            ):
                continue
            if not valid:
                unresolved.append(key)
                continue
            if body is None:
                body = world(cache, by_id[key])
                shapes[key] = (bounds, body, valid)
            distance = path.distance(body)
            if distance < cap:
                cap, nearest = distance, key
        return {
            "y_mm": y,
            "z_mm": z,
            "rigid_margin_mm": cap - radius,
            "nearest": nearest,
            "excluded_invalid": sorted(unresolved),
        }

    y = draft["selected"]["parameters"]["center_y"] + 99.057
    selected = line(y, 173.1)
    case = [
        line(a, b)
        for a, b in product([8, 10, 12, 14, 15.057, 17, 19, 21, 23], [170, 173.1, 176, 179])
    ]
    best = max(case, key=lambda row: row["rigid_margin_mm"])
    return {
        "selected_belt_tangent": selected,
        "best_sampled_line": best,
        "tests": case,
        "assumed_required_mm": 2.30,
        "clear_with_assumed_budget": best["rigid_margin_mm"] >= 2.30
        and not best["excluded_invalid"],
        "definition": "Rigid sphere clearance from straight centerline to exact retained and draft CAD. Intended contact surfaces excluded. Rescreen motion and foam contact physically.",
        "source": tree["source"],
    }


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    for name in ("cache", "chosen", "cassette", "output"):
        options.add_argument(name, type=Path)
    args = options.parse_args()
    report = clear(args.cache, args.chosen, args.cassette)
    save(args.output.parent, args.output.name, report)
    print(report["selected_belt_tangent"], report["best_sampled_line"])
