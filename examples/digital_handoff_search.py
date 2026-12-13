"""Search a piecewise cassette handoff using exact STEP point-to-solid distances."""

import argparse
import json
from itertools import pairwise, product
from pathlib import Path

import cadquery as cq

from mccad.mixtape import BALL, WALL, removal, world
from mccad.packages import save
from mccad.solids import extents
from mccad.transfer_cassette import RAMP_X

RADIUS = BALL / 2
CUTOFF = RADIUS + 10
REQUIRED = 2.30
START_X = -211.0


def candidates(cache, chosen, cassette):
    tree = json.loads((cache / "tree.json").read_text())
    result = {}
    for directory in (chosen, cassette):
        for path in sorted(directory.glob("*.step")):
            name = path.stem
            if directory == chosen and name not in {"part-window", "part-window-return"}:
                continue
            if directory == cassette and name in {"cassette", "belt-envelope", "support-guide"}:
                continue
            part = cq.importers.importStep(str(path)).val()
            result[name] = (extents(part), part.isValid(), part)
    for row in tree["instances"]:
        if removal(row) or row["id"] == WALL:
            continue
        x, y, z, u, v, w = row["bounds"]
        if u < START_X - CUTOFF or x > RAMP_X + CUTOFF or v < -80 or y > 115:
            continue
        if w < 80 or z > 274:
            continue
        valid = tree["definitions"][row["ref"]]["valid"]
        result[row["id"]] = (row["bounds"], valid, row)
    return tree["source"], result


def segment(first, second, obstacles, cache):
    edge = cq.Edge.makeLine(first, second)
    limits = extents(edge)
    nearest = []
    excluded = []
    possible = []
    for key, (bounds, valid, _) in obstacles.items():
        axis_gaps = [max(0, bounds[i] - limits[i + 3], limits[i] - bounds[i + 3]) for i in range(3)]
        if not valid and max(axis_gaps) <= CUTOFF:
            excluded.append(key)
        separation = sum(gap**2 for gap in axis_gaps)
        if separation <= CUTOFF**2:
            possible.append((separation, key, valid))
    limit = CUTOFF
    for separation, key, valid in sorted(possible):
        if not valid or separation > limit**2:
            continue
        bounds, valid, body = obstacles[key]
        if isinstance(body, dict):
            body = world(cache, body)
            obstacles[key] = (bounds, valid, body)
        distance = edge.distance(body)
        if distance <= limit:
            limit = distance
            nearest = [key]
    return {
        "from_mm": first,
        "to_mm": second,
        "nearest_valid": nearest,
        "rigid_margin_mm": limit - RADIUS,
        "unresolved_invalid": sorted(excluded),
    }


def search(cache, chosen, cassette):
    digest, obstacles = candidates(cache, chosen, cassette)
    # Keep the existing belt tangent through its last supported center. Let a
    # graded replacement guide adjust the downstream path, preserving its ramp datum.
    revision = json.loads((cassette / "cassette-review.json").read_text())
    parameters = revision["selected"]["parameters"]
    entry_y = parameters["center_y"] + 99.057
    height = 173.1
    start = (START_X, entry_y, height)
    idler = (parameters["idler_x"], entry_y, height)
    outlet = (RAMP_X, entry_y, height)
    nodes = [[start], [idler]]
    for x in (115.0, 155.0):
        nodes.append(
            [
                (x, y, z)
                for y, z in product((13.057, 15.057, 17.057, 19.057), (173.1, 175.1, 177.1, 179.1))
            ]
        )
    nodes.append([outlet])
    paths = {start: (float("inf"), 0.0, [])}
    tested = 0
    for first, second in pairwise(nodes):
        row = {}
        for a, b in product(first, second):
            prior, motion, history = paths[a]
            move = segment(a, b, obstacles, cache)
            tested += 1
            smoothness = motion + sum((b[i] - a[i]) ** 2 for i in (1, 2))
            score = (min(prior, move["rigid_margin_mm"]), -smoothness)
            if b not in row or score > row[b][:2]:
                row[b] = (*score, [*history, move])
        paths = {
            key: (margin, -negative_motion, moves)
            for key, (margin, negative_motion, moves) in row.items()
        }
    best, _, moves = paths[outlet]
    baseline = segment(start, outlet, obstacles, cache)
    return {
        "source": digest,
        "radius_mm": RADIUS,
        "required_assumed_margin_mm": REQUIRED,
        "segments_checked": tested,
        "straight": baseline,
        "best": {
            "rigid_margin_mm": best,
            "margin_with_allowance_mm": best - REQUIRED,
            "segments": moves,
        },
        "geometry_rule": "Exact center segment distance to every eligible BREP. The belt and support guide are intended contacts excluded from the distance metric. Nearby invalid bodies stay unresolved.",
        "constraints": "Fixed cassette belt tangent, installed idler center and stock ramp datum. Only two downstream guide positions vary. The result is a design-space bound for this sampled graph.",
        "acceptance": "review_only",
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for name in ("cache", "chosen", "cassette", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    found = search(args.cache, args.chosen, args.cassette)
    save(args.output.parent, args.output.name, found)
