"""Measure match-drilled plates, occupied space and purchase quantities from the issued solids."""

import csv
import json
import sys
from itertools import combinations
from math import dist, pi
from pathlib import Path

import cadquery as cq
import ezdxf

from .fastener_loads import group
from .inspection import make_plan
from .installed_check import obstruction, require_close
from .packages import save, sha
from .sequence import assemble
from .solids import extents
from .splice import RIVETS, STOCK, Splice, pattern_checks, stack_checks
from .splice_drawing import draw
from .travel_check import reopen


def holes(shape, expected, radius):
    found = []
    for face in shape.Faces():
        if face.geomType() != "CYLINDER":
            continue
        s = face._geomAdaptor()
        axis = s.Axis()
        p = axis.Location()
        require_close([s.Radius(), abs(axis.Direction().Z())], [radius, 1], "wrong bore or axis")
        found.append([p.X(), p.Y()])
    verify_pattern(found, expected)
    return sorted(found)


def verify_pattern(found, expected):
    if len(found) != len(expected) or any(min(dist(p, q) for q in found) > 1e-5 for p in expected):
        raise ValueError("missing, duplicate or misplaced bore")


def drawing(root, key, part, p, offset, width):
    path = root / f"{key}.dxf"
    face = cq.Workplane("XY").newObject(part.Faces()).faces(">Z").val()
    cq.exporters.exportDXF(cq.Workplane("XY").newObject(face.Wires()), str(path))
    doc = ezdxf.readfile(path)
    m = doc.modelspace()
    radii = [s.dxf.radius for s in m.query("CIRCLE")]
    require_close(radii, [p["diameter_mm"] / 2] * p["count"], "drill diameter")
    verify_pattern(
        [[s.dxf.center.x + offset, s.dxf.center.y] for s in m.query("CIRCLE")], p["holes_mm"]
    )
    edges = set()
    for e in m.query("LINE"):
        edges.add(frozenset((round(v.x, 5), round(v.y, 5)) for v in [e.dxf.start, e.dxf.end]))
    pts = [(0, 0), (p["length_mm"], 0), (p["length_mm"], width), (0, width)]
    if (
        doc.units != 4
        or len(m) != 4 + p["count"]
        or edges != {frozenset((pts[i - 1], pts[i])) for i in range(4)}
    ):
        raise ValueError("invalid cutting outline")


def issue(root, spec, p, plan):
    rivet = RIVETS[p["rivet"]]
    sheet = STOCK[p["sheet_sku"]]
    nesting = sheet.nest(p["length_mm"], spec.width_mm, spec.quantity)
    if nesting["per_sheet"] < 1:
        raise ValueError("stock too small")
    orders = [
        sheet.record()
        | {"quantity": nesting["sheets"], "subtotal_usd_cents": nesting["subtotal_usd_cents"]},
        rivet.record() | {"quantity": spec.quantity * p["count"], "subtotal_usd_cents": None},
    ]
    save(
        root,
        "procurement.json",
        {
            "orders": orders,
            "nesting": nesting,
            "on_hand": {
                "material": "6061-T6 aluminum",
                "thickness_mm": spec.upper_mm,
                "blanks": spec.quantity,
            },
            "unpriced": ["rivet pack pricing", "upper material", "tools, labor, tax and shipping"],
        },
    )
    with (root / "buy.csv").open("w", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "vendor",
                "sku",
                "unit",
                "quantity",
                "price_usd_cents",
                "subtotal_usd_cents",
                "url",
                "status",
            ],
            extrasaction="ignore",
            lineterminator="\n",
        )
        w.writeheader()
        w.writerows(orders)
    with (root / "make.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            [
                "part",
                "quantity",
                "material",
                "source",
                "length_mm",
                "width_mm",
                "thickness_mm",
                "outline",
                "operation",
            ]
        )
        for name, t, stock in [
            ("upper", spec.upper_mm, "on hand"),
            ("lower", p["lower_mm"], sheet.sku),
        ]:
            w.writerow(
                [
                    name,
                    spec.quantity,
                    "6061-T6",
                    stock,
                    p["length_mm"],
                    spec.width_mm,
                    t,
                    name + ".dxf",
                    "cut blank, fixture together, match drill per drill.csv, deburr",
                ]
            )
    with (root / "drill.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            [
                "pin",
                "upper_x_mm",
                "lower_x_mm",
                "y_mm",
                "diameter_mm",
                "plus_minus_mm",
                "max_mismatch_mm",
            ]
        )
        for i, (x, y) in enumerate(p["holes_mm"]):
            w.writerow(
                [
                    i,
                    x,
                    x - (spec.span_mm - p["length_mm"]),
                    y,
                    p["diameter_mm"],
                    spec.hole_tolerance_mm,
                    spec.mismatch_mm,
                ]
            )
    save(
        root,
        "sequence.json",
        assemble(
            plan,
            [
                ("Lower sheet", 0.25, 1.65, [([["lower"]], (390, 0, -45), 0, 0)]),
                ("Align upper holes", 1.8, 3.65, [([["upper"]], (-280, 0, 135), 0, 0)]),
                (
                    "Insert rivet envelopes",
                    3.85,
                    6.35,
                    [([[f"pin_{i}"] for i in range(p["count"])], (0, 0, 145), 1.15, 0)],
                ),
            ],
            7.5,
        ),
    )


def check(root):
    case = json.loads((root / "splice.json").read_text())
    for name, h in case["sha256"].items():
        if Path(name).name != name or sha(root / name) != h:
            raise ValueError("splice assets changed")
    spec = Splice.model_validate(case["requirement"])
    p = case["design"]
    r = RIVETS[p["rivet"]]
    plan = json.loads((root / "plan.json").read_text())
    parts, objects = reopen(root, plan)
    start = spec.span_mm - p["length_mm"]
    low = -p["lower_mm"]
    high = spec.upper_mm
    observed = {}
    for key, x, lo, hi in [("lower", start, low, 0), ("upper", 0, 0, high)]:
        shape = objects[key]
        require_close(
            extents(shape), [x, 0, lo, x + p["length_mm"], spec.width_mm, hi], "panel dimensions"
        )
        require_close([shape.Volume() / (hi - lo)], [p["area_mm2"]], "net sheet area")
        observed[key] = holes(shape, p["holes_mm"], r.drill_mm / 2)
        drawing(root, key, parts[key], p, x, spec.width_mm)
    points = p["holes_mm"]
    registration = max(min(dist(q, u) for q in observed["lower"]) for u in observed["upper"])
    require_close(
        [registration, objects["upper"].distance(objects["lower"])], [0, 0], "sheet alignment"
    )
    tool_blocks = []
    obstacles = {
        f"obstacle_{i}": cq.Solid.makeCylinder(k.radius_mm, 60, (k.x_mm, k.y_mm, high))
        for i, k in enumerate(spec.keepouts)
    }
    for i, (x, y) in enumerate(points):
        key = f"pin_{i}"
        pin = objects[key]
        radius = r.flange_mm / 2
        require_close(
            extents(pin),
            [x - radius, y - radius, high - r.reach_mm, x + radius, y + radius, high + r.head_mm],
            "pin orientation or dimensions",
        )
        cross = pin.intersect(cq.Solid.makeBox(16, 16, high - low, (x - 8, y - 8, low)))
        require_close(
            [cross.Volume(), pin.distance(objects["upper"]), pin.distance(objects["lower"])],
            [pi * (r.body_mm / 2) ** 2 * (high - low), 0, (r.drill_mm - r.body_mm) / 2],
            "shaft or seat",
        )
        tool = cq.Solid.makeCylinder(spec.tool_radius_mm, 60, (x, y, high))
        other = {k: s for k, s in objects.items() if k.startswith("pin_") and k != key} | obstacles
        hit = obstruction(tool, {k: (s, extents(s)) for k, s in other.items()})
        if hit:
            tool_blocks.append([key, hit])
    pitch = min(dist(a, b) for a, b in combinations(points, 2))
    edge = min(min(x - start, p["length_mm"] - x, y, spec.width_mm - y) for x, y in points)
    access = min(
        (dist([k.x_mm, k.y_mm], point) - k.radius_mm for k in spec.keepouts for point in points),
        default=5000,
    )
    checks = [
        c.evidence()
        for c in stack_checks(spec, -low, r) + pattern_checks(spec, r, pitch, edge, access)
    ]
    peak = 0
    for removed in range(-1, len(points) if spec.check_rivet_loss else 0):
        active = [xy for i, xy in enumerate(observed["upper"]) if i != removed]
        for load in spec.loads:
            peak = max(
                peak, group(active, [0, spec.width_mm / 2], [load.fx_n, load.fy_n])["peak_n"]
            )
    save(
        root,
        "fit.json",
        {
            "holes_mm": observed,
            "registration_mm": registration,
            "edge_mm": edge,
            "pitch_mm": pitch,
            "nominal_radial_gap_mm": round((r.drill_mm - r.body_mm) / 2, 6),
            "screen_peak_n": peak,
            "violations": [e["metric"] for e in checks if not e["passed"]] + tool_blocks,
            "checks": checks,
            "dxf_verified": True,
        },
    )
    issue(root, spec, p, plan)
    make_plan(root, spec, p, r, case["sha256"]["assembly.step"])
    draw(root, spec, p, r, case["sha256"]["assembly.step"])


if __name__ == "__main__":
    check(Path(sys.argv[1]))
