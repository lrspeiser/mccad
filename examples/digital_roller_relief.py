"""Compare CAD-only relief at the Mixtape cross-feed without assuming measured fits."""

import argparse
import json
from itertools import product
from pathlib import Path

import cadquery as cq

from examples.digital_handoff_search import RADIUS, REQUIRED, START_X, segment
from mccad.mixtape import SOURCE, WALL, removal, world
from mccad.packages import save
from mccad.solids import extents
from mccad.transfer_cassette import RAMP_X

ROLLER_IDS = ("1.11.30.77:0", "1.11.32:5")
TRAY_PARTS = (
    "window",
    "window-return",
    "floor",
    "cheek-left",
    "cheek-right",
    "rear",
    "gate",
    "bridge",
    "web-left",
    "web-right",
)
MOVE_MM = (0, 2, 3, 4, 5, 6)
Z_CENTER = 173.1


def obstacles(cache, tray, cassette):
    tree = json.loads((cache / "tree.json").read_text())
    if tree["source"] != SOURCE:
        raise ValueError("expected the pinned Team 971 STEP")
    retained = {
        row["id"]: (row["bounds"], tree["definitions"][row["ref"]]["valid"], row)
        for row in tree["instances"]
        if not removal(row) and row["id"] != WALL
    }
    extras = {f"tray/{name}": tray / f"part-{name}.step" for name in TRAY_PARTS}
    extras.update(
        {
            f"cassette/{p.stem}": p
            for p in sorted(cassette.glob("*.step"))
            if p.stem not in {"cassette", "belt-envelope", "support-guide"}
        }
    )
    for name, path in extras.items():
        shape = cq.importers.importStep(str(path)).val()
        retained[name] = (extents(shape), shape.isValid(), shape)
    return retained


def bounds_overlap(one, two):
    return all(min(one[i + 3], two[i + 3]) > max(one[i], two[i]) + 1e-5 for i in range(3))


def overlap_set(cache, fixed, shape):
    """Compare stock versus shifted contacts using the identical stock obstacles."""
    hits, unresolved = {}, []
    bounds = extents(shape)
    for key, (limits, valid, body) in fixed.items():
        if not bounds_overlap(bounds, limits):
            continue
        if not valid:
            unresolved.append(key)
            continue
        if isinstance(body, dict):
            body = world(cache, body)
            fixed[key] = (limits, valid, body)
        if not body.Solids():
            unresolved.append(key)
            continue
        volume = abs(shape.intersect(body).Volume())
        if volume > 1e-4:
            hits[key] = volume
    return hits, sorted(unresolved)


def assess(cache, tray, cassette):
    fixed = obstacles(cache, tray, cassette)
    rollers = [world(cache, fixed.pop(key)[2]) for key in ROLLER_IDS]
    if any(not body.isValid() or len(body.Solids()) != 1 for body in rollers):
        raise ValueError("roller definition changed")
    down = {d: rollers[0].translate((0, 0, -d)) for d in MOVE_MM}
    up = {d: rollers[1].translate((0, 0, d)) for d in MOVE_MM}
    seed = json.loads((cassette / "cassette-review.json").read_text())
    current_y = seed["selected"]["parameters"]["center_y"] + 99.057
    outcomes = []
    for offset_y, offset_z in product((0, 1, 2, 3, 4), (-3, -2, -1, 0, 1, 2, 3)):
        y, z = current_y + offset_y, Z_CENTER + offset_z
        a, b = (START_X, y, z), (RAMP_X, y, z)
        fixed_check = segment(a, b, fixed, cache)
        edge = cq.Edge.makeLine(a, b)
        lower = {d: edge.distance(body) - RADIUS for d, body in down.items()}
        upper = {d: edge.distance(body) - RADIUS for d, body in up.items()}
        for floor_mm, pinch_mm in product(MOVE_MM, repeat=2):
            amounts = {
                ROLLER_IDS[0]: lower[floor_mm],
                ROLLER_IDS[1]: upper[pinch_mm],
                (fixed_check["nearest_valid"] or ["outside bounded search"])[0]: fixed_check[
                    "rigid_margin_mm"
                ],
            }
            nearest = min(amounts, key=amounts.get)
            outcomes.append(
                {
                    "ball_center_yz_mm": [y, z],
                    "ball_offset_yz_mm": [offset_y, offset_z],
                    "roller_delta_z_mm": [-floor_mm, pinch_mm],
                    "nominal_margin_mm": amounts[nearest],
                    "assumed_margin_mm": amounts[nearest] - REQUIRED,
                    "limiting_occurrence": nearest,
                    "unresolved_invalid": fixed_check["unresolved_invalid"],
                }
            )
    original = next(
        row
        for row in outcomes
        if row["roller_delta_z_mm"] == [0, 0] and row["ball_offset_yz_mm"] == [0, 0]
    )
    pool = [row for row in outcomes if row["assumed_margin_mm"] >= 0.5]
    selected = min(
        pool,
        default=None,
        key=lambda row: (
            sum(map(abs, row["roller_delta_z_mm"])),
            sum(map(abs, row["ball_offset_yz_mm"])),
            -row["assumed_margin_mm"],
        ),
    )
    contacts = {}
    for axis, (identifier, before, shapes) in enumerate(
        zip(ROLLER_IDS, rollers, ({-d: shape for d, shape in down.items()}, up), strict=True)
    ):
        stock, stock_unresolved = overlap_set(cache, fixed, before)
        for offset in sorted({row["roller_delta_z_mm"][axis] for row in pool}):
            updated, updated_unresolved = overlap_set(cache, fixed, shapes[offset])
            contacts[identifier, offset] = {
                "occurrence": identifier,
                "delta_z_mm": offset,
                "original_overlap_mm3": stock,
                "shifted_overlap_mm3": updated,
                "added_overlaps": sorted(set(updated) - set(stock)),
                "increased_overlap": {
                    key: volume - stock[key]
                    for key, volume in updated.items()
                    if key in stock and volume > stock[key] + 1e-4
                },
                "removed_overlaps": sorted(set(stock) - set(updated)),
                "unresolved_invalid_or_surface": sorted(set(stock_unresolved + updated_unresolved)),
            }
    clear_installations = 0
    for candidate in pool:
        pair = [
            contacts[key] for key in zip(ROLLER_IDS, candidate["roller_delta_z_mm"], strict=True)
        ]
        if all(not row["added_overlaps"] and not row["increased_overlap"] for row in pair):
            clear_installations += 1
    return {
        "source": SOURCE,
        "assumed_allowance_mm": REQUIRED,
        "review_reserve_mm": 0.5,
        "candidates": len(outcomes),
        "candidates_with_review_reserve": len(pool),
        "candidates_without_new_fixed_solid_contacts": clear_installations,
        "previous": original,
        "best_with_unmoved_rollers": max(
            (row for row in outcomes if row["roller_delta_z_mm"] == [0, 0]),
            key=lambda row: row["assumed_margin_mm"],
        ),
        "lowest_axis_travel_with_review_reserve": selected,
        "best_clearance": max(outcomes, key=lambda row: row["assumed_margin_mm"]),
        "installation_contacts": list(contacts.values()),
        "scope": "Rigid spherical cross-feed line against exact valid STEP geometry. The two rollers translate vertically as separate CAD bodies. The original support guide and belt are intentional contact surfaces and remain outside this geometric test. Route transitions, drive alignment, moving interfaces and measured foam behavior remain unverified.",
        "stage": "digital_concept",
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for name in ("cache", "tray", "cassette", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    found = assess(args.cache, args.tray, args.cassette)
    save(args.output.parent, args.output.name, found)
