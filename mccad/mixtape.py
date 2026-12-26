"""One release-specific change set. Match only the archived Onshape AP242 source."""

import itertools
from math import atan, degrees, sqrt

import cadquery as cq

from .exchange import placement
from .mixtape_pin import SOURCE
from .packages import save
from .solids import extents

WALL = "1.11.24.31:1"
BALL = 5.91 * 25.4
X = -211
SLOPE = 0.18


def removal(p):
    key = p["id"]
    for group, reason in [
        ("1.9.", "negative-X head"),
        ("1.8.", "second ramp"),
        ("1.11.31.", "two-way separator"),
    ]:
        if key.startswith(group):
            return reason
    if not key.startswith("1.5."):
        return None
    if key == "1.5.532:10":
        return "second rotating gear"
    x, _, _, u, _, z = p["bounds"]
    if x + u >= 0 or z < 269.1 or key == "1.5.223:0":
        return None
    if p["names"][-1].startswith(("COMPOUND", "Mega Gusset", "WCP-2066", "Horizontal Side Tube")):
        return None
    return "second station drive, ring and hardware"


def box(x, y, z, w, d, h):
    return cq.Solid.makeBox(w, d, h, (x, y, z))


def floor(y):
    return 355 + SLOPE * (62 - y)


def wedge(x, w, a, b, low, high):
    return (
        cq.Workplane("YZ", origin=(x, 0, 0))
        .polyline([(a, low(a)), (b, low(b)), (b, high(b)), (a, high(a))])
        .close()
        .extrude(w)
        .val()
    )


def parts(wall):
    # Keep the original folded wall, changing only the discharge opening.
    cut = wall.cut(box(-303, 10, 344, 184, 47, 200))
    main, lip = sorted(cut.Solids(), key=lambda s: s.Volume(), reverse=True)
    yield "window", main
    yield "window-return", lip
    yield "floor", wedge(-296, 170, -297, 96, lambda y: floor(y) - 3, floor)
    for k, x in [("left", -299), ("right", -126)]:
        yield "cheek-" + k, wedge(x, 3, -297, 78, lambda y: floor(y) - 3, lambda y: floor(y) + 122)
    yield "rear", box(-299, -300, floor(-297) - 3, 176, 3, 125)
    # Removable stop. Lift clear before feeding. No actuator implied.
    yield "gate", box(-296, 23, floor(23) + 0.1, 170, 3, 87)
    yield "bridge", box(-300, -290, 284.099, 178, 287, 4)
    for k, x in [("left", -291), ("right", -137)]:
        yield "web-" + k, wedge(x, 6, -285, -8, lambda y: 288.099, lambda y: floor(y) - 3)
    # Simplified cross-feed cassette with a continuous return belt and two drums.
    a, b = -278, 82
    cy = -84

    def oval(r, z, h):
        return (
            cq.Workplane("XY", origin=((a + b) / 2, cy, z))
            .slot2D(b - a + 2 * r, 2 * r)
            .extrude(h)
            .val()
        )

    yield "belt", oval(24, 132, 78).cut(oval(21, 130, 82))
    for key, x in [("drive", a), ("idler", b)]:
        yield (
            key,
            cq.Solid.makeCylinder(21, 80, (x, cy, 131)).cut(
                cq.Solid.makeCylinder(5, 82, (x, cy, 130))
            ),
        )
        yield key + "-shaft", cq.Solid.makeCylinder(5, 100, (x, cy, 121))
    for key, z in [("bottom", 121), ("top", 216)]:
        plate = box(a - 25, cy - 26, z, b - a + 50, 52, 5)
        for x in [a, b]:
            plate = plate.cut(cq.Solid.makeCylinder(5.3, 7, (x, cy, z - 1)))
        yield key, plate
    for tag, x in [("a", -247), ("b", -176)]:
        yield "hanger-" + tag, box(x, cy - 22, 221, 6, 24, 63.099)
    yield "motor-envelope", cq.Solid.makeCylinder(25, 78, (a, cy, 43))


def world(cache, row):
    return cq.Shape.importBin(str(cache / (row["ref"] + ".bin"))).moved(placement(row["matrix"]))


def screen(new, others, cache):
    def overlap(a, b):
        return all(a[i] < b[i + 3] - 1.0e-5 and a[i + 3] > b[i] + 1.0e-5 for i in range(3))

    hits = []
    tested = 0
    loaded = {}
    for i, (k, s) in enumerate(new.items()):
        bb = extents(s)
        for row in others:
            if not overlap(bb, row["bounds"]):
                continue
            key = row["id"]
            if key not in loaded:
                loaded[key] = world(cache, row)

            # This screen excludes contacts between the original wall and retained hardware.
            if k.startswith("window"):
                continue
            tested += 1
            vol = s.intersect(loaded[key]).Volume()
            if abs(vol) > 1.0e-4:
                hits.append([k, key, vol])
        for other, t in list(new.items())[:i]:
            if not overlap(bb, extents(t)):
                continue
            tested += 1
            vol = s.intersect(t).Volume()
            if abs(vol) > 1.0e-4:
                hits.append([k, other, vol])
    return {"tested": tested, "overlaps": hits}


def change(data, cache, root):
    old = data["instances"]
    removed = [
        {"id": p["id"], "name": p["names"][-1], "reason": removal(p)} for p in old if removal(p)
    ]
    left = [p for p in old if not removal(p) and p["id"] != WALL]
    wall = world(cache, next(p for p in old if p["id"] == WALL))
    new = dict(parts(wall))
    for k, v in new.items():
        if len(v.Solids()) != 1 or not v.isValid():
            raise ValueError("invalid new part " + k)
        v.exportStep(str(root / ("part-" + k + ".step")))
    checks = screen(new, left, cache)
    report = {
        "suppressed": removed,
        "remaining": len(left),
        "changed_wall": WALL,
        "new": list(new),
        "fit": checks,
    }
    save(root, "changes.json", report)
    return new, left, report


def probe(data, cache, left, new):
    """Distance from each continuous path to the CAD boundary. Also test closed tray positions."""
    rad = BALL / 2
    loaded = {}

    def clearance(a, b, items, add):
        probe = cq.Edge.makeLine(a, b) if a != b else cq.Vertex.makeVertex(*a)
        best = rad + 15
        source = None

        def test(bb):
            return all(
                bb[j] < max(a[j], b[j]) + best and bb[j + 3] > min(a[j], b[j]) - best
                for j in range(3)
            )

        for p in items:
            if not test(p["bounds"]):
                continue
            if p["id"] not in loaded:
                loaded[p["id"]] = world(cache, p)
            body = loaded[p["id"]]
            gap = probe.distance(body)
            if gap < best:
                best, source = gap, p["id"]
            if best < 1.0e-5:
                break
        for k, body in add.items():
            if test(extents(body)):
                gap = probe.distance(body)
                if gap < best:
                    best, source = gap, k
        return {"margin_mm": round(best - rad, 4), "nearest": source}

    def on_floor(y):
        return [X, y, floor(y) + rad * sqrt(1 + SLOPE**2)]

    runs = {}
    for name, a, b in [
        ("rear-seat", on_floor(-217), on_floor(-217)),
        ("front-seat", on_floor(-60), on_floor(-60)),
        ("tray-out", on_floor(-217), on_floor(96)),
        ("cross-feed", [-211, 15.057, 173.1], [209.55, 15.057, 173.1]),
        ("under-top-roller", [209.55, 93, 180], [209.55, 15.057, 173.1]),
        ("ramp-entry", [209.55, 15.057, 173.1], [209.55, -90, 166]),
    ]:
        parts = new if name.endswith("seat") else {k: v for k, v in new.items() if k != "gate"}
        runs[name] = {
            "start": a,
            "end": b,
            "before": clearance(a, b, data["instances"], {}),
            "after": clearance(a, b, left, parts),
        }
    without_belt = {k: v for k, v in new.items() if k != "belt"}
    runs["cross-feed"]["rigid_excluding_belt"] = clearance(
        [-211, 15.057, 173.1], [209.55, 15.057, 173.1], left, without_belt
    )
    runs["cross-feed"]["rejected_line"] = clearance(
        [-211, 0, 170], [209.55, 0, 170], left, without_belt
    )
    # Test the connecting route as one continuous polyline. The intermediate
    # centers are proposed waypoints, not a simulated gravity trajectory.
    route = [
        on_floor(96),
        on_floor(120),
        [X, 190, 392],
        [X, 190, 262],
        [X, 179, 246],
        [X, 155, 237],
        [X, 133, 222],
        [X, 115, 206],
        [X, 98, 185],
        [X, 83, 178],
        [X, 62, 171.5],
        [X, 40, 170.8],
        runs["cross-feed"]["start"],
    ]
    gate_out = {k: v for k, v in new.items() if k != "gate"}
    drop = [
        dict(start=a, end=b, **clearance(a, b, left, gate_out))
        for a, b in itertools.pairwise(route)
    ]
    return {
        "handoff": {
            "segments": drop,
            "minimum_margin_mm": min(x["margin_mm"] for x in drop),
            "rigid_clear": all(x["margin_mm"] >= -0.0001 for x in drop),
            "limits": "Proposed centerline from tray lip to cross-feed start with gate removed. No contact dynamics or claim that a free ball will follow this path.",
        },
        "ball_mm": BALL,
        "slope_deg": degrees(atan(SLOPE)),
        "seat_separation_mm": 157 * sqrt(1 + SLOPE**2),
        "paths": runs,
        "limits": "Rigid sphere to nominal CAD surfaces. Negative margin means interference or required compression. Seats use closed gate. Tray-out and transfers use gate removed. Independent segments, no dynamic throughput, travel or jam test.",
    }


def produce(data, cache, root):
    from .exchange import mesh, review_color, transform
    from .step_instances import IDENTITY, groups_for, verify_instances, write_instances

    if data.get("source") != SOURCE:
        raise ValueError("This edit recipe requires the exact championship STEP digest")
    new, left, report = change(data, cache, root)
    if report["fit"]["overlaps"]:
        raise ValueError("change intersects retained geometry")
    save(root, "flow.json", probe(data, cache, left, new))
    out = root / "single.step"
    extra = []
    defs = {}
    for k, v in new.items():
        v = v.Solids()[0]
        rf = "added-" + k
        extra.append(
            {
                "id": rf,
                "ref": rf,
                "parent": "revised",
                "names": ["Mixtape", "Revised", k],
                "matrix": transform(cq.Location()),
                "bounds": list(extents(v)),
            }
        )
        defs[rf] = {
            "kind": "Solid",
            "valid": v.isValid(),
            "triangles": mesh(root, rf, v),
            "rgba": review_color(k),
        }
    save(root, "delta.json", {"definitions": defs, "instances": extra})
    expected = left + extra
    raw = {}
    for i in left:
        if i["ref"] not in raw:
            raw[i["ref"]] = cq.Shape.importBin(str(cache / (i["ref"] + ".bin")))
    exact = cq.Compound.makeCompound(
        [raw[i["ref"]].moved(placement(i["matrix"])) for i in left] + list(new.values())
    )
    exact.exportBrep(str(root / "single.brep"))
    if len(cq.Shape.importBrep(str(root / "single.brep")).Solids()) != len(exact.Solids()):
        raise ValueError("BREP count changed")
    shapes = raw | {"added-" + key: shape.Solids()[0] for key, shape in new.items()}
    groups = groups_for(data) | {"revised": {"name": "Outpace changes", "matrix": IDENTITY}}
    write_instances(out, expected, data["definitions"] | defs, shapes, groups)
    result = verify_instances(out, expected, shapes, groups, flat_failures=True)
    if result["new_invalid_ids"]:
        raise ValueError(f"STEP introduced invalid geometry at {result['new_invalid_ids']}")
    save(root, "reopened.json", result)
    return result
