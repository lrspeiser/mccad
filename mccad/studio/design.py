"""Regenerate a replacement swerve drivebase from the KitBot reference and imported modules."""

import functools
import time
from typing import Literal

from pydantic import Field

from ..validation import Strict
from .session import Vendor, change, current, folder, root, state


class Edit(Strict):
    vendor: Vendor | None = None
    width: float | None = Field(default=None, ge=520, le=850)
    depth: float | None = Field(default=None, ge=520, le=850)
    corner_cutback: float | None = Field(default=None, ge=0, le=100)
    wall: float | None = Field(default=None, ge=1.5, le=3.2)
    battery_x: float | None = Field(default=None, ge=-350, le=350)
    battery_y: float | None = Field(default=None, ge=-350, le=350)
    battery_z: float | None = Field(default=None, ge=10, le=240)
    battery_yaw: Literal[0, 90, 180, 270] | None = None


@functools.lru_cache(4)
def source(key):
    from .stock import prepare

    return prepare(root() / "assets", key)


@functools.lru_cache(4)
def parts(key):
    from .stock import solids

    return solids(key, source(key))


def bounds(rows):
    return [round((min if j < 3 else max)(box[j] for box in rows), 5) for j in range(6)]


def merge(b):
    return bounds([r["box"] for r in b])


def base():
    rows = source("kitbot")["items"]
    occ = {r["id"]: r["box"] for r in rows}
    bar = occ["1.231.29.5.36"]
    front = occ["1.231.3"]
    battery = occ["1.231.28.20"]
    ground = occ["1.231.20.2.1"][2]
    return {
        "width": round(bar[3] - bar[0], 3),
        "depth": round(bar[4] - front[1], 3),
        "battery_x": round((battery[3] + battery[0] - bar[3] - bar[0]) / 2, 3),
        "battery_y": round((battery[4] + battery[1] - bar[4] - front[1]) / 2, 3),
        "battery_z": round(battery[2] - ground, 3),
        "battery_yaw": 0,
        "wall": 1.59,
    }


def subset():
    return [i for i, r in enumerate(source("kitbot")["items"]) if r["id"].startswith("1.231.28.")]


def orientation(vendor, corner=0):
    import numpy as np

    from ..swerve import ROTATIONS

    axis = (
        [[0, 0, 1], [1, 0, 0], [0, 1, 0]] if vendor == "rev" else [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
    )
    return np.array(ROTATIONS[corner]) @ axis


def transform(b, r, t):
    import numpy as np

    pts = np.array(b).reshape(2, 3) @ np.asarray(r).T + t
    return [round(float(v), 4) for v in [*pts.min(0), *pts.max(0)]]


def circles(key, part):
    row = next(i for i, r in enumerate(source(key)["items"]) if r["id"] == part)
    shape = parts(key)[row]
    holes = set()
    for f in shape.Faces():
        if f.geomType() != "CYLINDER":
            continue
        c = f._geomAdaptor().Cylinder()
        x, _, z = c.Location().Coord()
        if abs(c.Axis().Direction().Y()) > 0.9999 and 1.6 < c.Radius() < 4:
            holes.add((round(x, 3), round(z, 3), round(c.Radius(), 4)))
    return sorted(holes)


def interface(vendor):
    rows = source(vendor)["items"]
    b = merge(rows)
    if vendor != "rev":
        from ..swerve import HOLES, OFFSET, Z

        taps = circles(vendor, "1.1")
        centers = {
            (round(x + OFFSET, 2), round(-z + OFFSET, 2))
            for x, z, r in taps
            if abs(r - 2.0193) < 0.01
        }
        holes = sorted(centers.intersection({(round(x, 2), round(y, 2)) for x, y in HOLES}))
        return {
            "offset": OFFSET,
            "base": Z,
            "holes": holes,
            "expected": len(HOLES),
            "drill": 5.30,
            "ground": -b[1],
            "plate": "1.1",
            "measured": taps,
        }
    # REV modules straddle a tube corner. Compare both plate bore patterns.
    low = circles("rev", "1.10")
    high = circles("rev", "1.11")
    axes = {
        (z, x)
        for x, z, r in low
        if any(abs(x - a) < 0.02 and abs(z - c) < 0.02 for a, c, _ in high)
    }
    choices = []
    for v in (44.45, 57.15, 69.85, 82.55):
        holes = sorted(
            (round(x + v, 3), round(y + v, 3))
            for x, y in axes
            if (abs(x + v - 12.7) < 0.05 and y + v > 35)
            or (abs(y + v - 12.7) < 0.05 and x + v > 35)
        )
        choices.append((len(holes), v, holes))
    _, offset, holes = max(choices)
    return {
        "offset": offset,
        "base": 69.85,
        "ground": -b[1],
        "holes": holes,
        "expected": max(4, len(holes)),
        "plate": "1.10 + 1.11",
        "measured": low,
        "upper": high,
        "drill": 5.5,
    }


def layout(p, reference=None):
    import numpy as np

    from ..swerve import ROTATIONS

    vendor = p["vendor"]
    if reference:
        kit_info, module = reference
        kit = kit_info["items"]
        modules = module["items"]
        interface_data = module["interface"]
    else:
        kit = source("kitbot")["items"]
        modules = source(vendor)["items"]
        interface_data = interface(vendor)
    offset = interface_data["offset"]
    z = interface_data["base"]
    w = p["width"]
    d = p["depth"]
    h = 25.4
    corners = [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]
    groups = []
    holes = []
    module_boxes = []
    for i, xy in enumerate(corners):
        R = orientation(vendor, i)
        t = [x + (1 if x < 0 else -1) * offset for x in xy] + [interface_data["ground"]]
        groups.append({"id": "module-" + str(i), "origin": t, "rotation": R.tolist()})
        module_boxes.append([transform(row["box"], R, t) for row in modules])
        for u, v in interface_data["holes"]:
            holes.append((np.array(ROTATIONS[i])[:2, :2] @ [u, v] + xy).tolist())
    tubes = [
        [-w / 2, -d / 2, z, w / 2, -d / 2 + h, z + 50.8],
        [-w / 2, d / 2 - h, z, w / 2, d / 2, z + 50.8],
        [-w / 2, -d / 2 + h, z, -w / 2 + h, d / 2 - h, z + 50.8],
        [w / 2 - h, -d / 2 + h, z, w / 2, d / 2 - h, z + 50.8],
    ]
    gap = p.get("corner_cutback", 0)
    if gap:
        for i, tube in enumerate(tubes):
            axis = 0 if i < 2 else 1
            dist = gap if i < 2 else max(0, gap - 25.4)
            tube[axis] += dist
            tube[axis + 3] -= dist
    pack = next(row["box"] for row in kit if row["id"] == "1.231.28.20")
    R = np.array(ROTATIONS[int(p["battery_yaw"] / 90)])
    t = np.array([p["battery_x"], p["battery_y"], p["battery_z"]]) - R @ [
        (pack[0] + pack[3]) / 2,
        (pack[1] + pack[4]) / 2,
        pack[2],
    ]
    bat = [transform(row["box"], R, t) for row in kit if row["id"].startswith("1.231.28.")]
    sweep = bounds(bat)
    sweep[2] = -240

    def clearance(box):
        return max(max(sweep[i] - box[i + 3], box[i] - sweep[i + 3]) for i in range(3))

    gaps = [
        (round(clearance(b), 3), name)
        for name, b in [(f"rail-{i}", b) for i, b in enumerate(tubes)]
        + [
            (f"module-{i}/{row['id']}", b)
            for i, boxes in enumerate(module_boxes)
            for row, b in zip(modules, boxes)
        ]
    ]
    margin, closest = min(gaps)
    floor = bounds(bat)[2]
    ref = reference[0]["base"] if reference else base()
    limit = round(max(abs(w - ref["width"]), abs(d - ref["depth"])), 3)
    return {
        "frame": tubes,
        "modules": groups,
        "module_bounds": [bounds(b) for b in module_boxes],
        "holes": holes,
        "battery": {
            "origin": t.tolist(),
            "rotation": R.tolist(),
            "box": bounds(bat),
            "case": transform(pack, R, t),
        },
        "interface": interface_data,
        "checks": [
            {
                "name": "Original frame footprint",
                "ok": limit <= 1,
                "value": limit,
                "detail": "maximum deviation, limit 1 mm",
            },
            {
                "name": "Vendor mounting axes",
                "ok": len(holes) == 4 * interface_data["expected"],
                "value": len(holes),
                "detail": "matched XY bore axes, not fastener engagement",
            },
            {
                "name": "Battery ground clearance",
                "ok": floor >= 40,
                "value": round(floor, 3),
                "detail": "lowest tray hardware, minimum 40 mm",
            },
            {
                "name": "Battery service corridor",
                "ok": margin >= 8,
                "value": margin,
                "detail": f"minimum box separation to {closest}, need 8 mm",
            },
            {
                "name": "Battery top",
                "ok": bounds(bat)[5] <= 235,
                "value": bounds(bat)[5],
                "detail": "maximum height 235 mm",
            },
            {
                "name": "Battery inside drivebase",
                "ok": all(
                    abs(sweep[j]) <= v / 2 - 25.4 for j, v in [(0, w), (1, d), (3, w), (4, d)]
                ),
                "value": None,
                "detail": "tray must stay between frame rails",
            },
        ],
    }


def rails(plan, wall):
    import cadquery as cq

    items = []
    bores = 0
    for x, y, z, u, v, w in plan["frame"]:
        dx, dy, dz = u - x, v - y, w - z
        a, b = (-1, wall) if dx > dy else (wall, -1)
        body = cq.Solid.makeBox(dx, dy, dz, (x, y, z))
        inner = cq.Solid.makeBox(dx - 2 * a, dy - 2 * b, dz - 2 * wall, (x + a, y + b, z + wall))
        cuts = [
            cq.Solid.makeCylinder(plan["interface"]["drill"] / 2, dz + 2, (a, b, z - 1))
            for a, b in plan["holes"]
            if x < a < u and y < b < v
        ]
        bores += len(cuts)
        tube = body.cut(inner, *cuts)
        if not tube.isValid() or len(tube.Solids()) != 1:
            raise ValueError("Invalid rail solid")
        items.append(tube)
    if bores != len(plan["holes"]):
        raise ValueError("A proposed bore misses the rail.")
    return items


def revise(thread, token, edit, why):
    s = state(thread)
    if len([r for r in s["revisions"] if r["turn"] == token]) >= 6:
        raise ValueError("Six revisions reached. Report remaining issues.")
    head = next((r["parameters"] for r in s["revisions"] if r["id"] == s["active"]), base())
    p = head | edit.model_dump(exclude_none=True)
    if "vendor" not in p:
        raise ValueError("Select a vendor for the first build.")
    if head == p:
        raise ValueError("No change requested")
    marked = current(s, token).get("preview", {})
    if marked.get("move") and (marked["parent"] != s["active"] or p != marked["parameters"]):
        raise ValueError("This change no longer matches the marked preview")
    plan = layout(p)
    tubes = rails(plan, p["wall"])
    plan["checks"].append(mount_check(p, plan, tubes))
    i = len(s["revisions"]) + 1
    out = folder(thread) / f"r{i}-{token[:8]}"
    out.mkdir(exist_ok=True)
    plan["checks"].append(
        {
            "name": "Frame solids",
            "ok": len(tubes) == 4 and all(t.isValid() for t in tubes),
            "value": len(tubes),
            "detail": "Hollow rails verified in memory. STEP readback runs on export.",
        }
    )
    item = {
        "id": i,
        "turn": token,
        "why": why,
        "parent": s["active"],
        "parameters": p,
        "plan": plan,
        "path": out.name,
        "passed": all(t["ok"] for t in plan["checks"]),
        "volume_mm3": round(sum(s.Volume() for s in tubes), 2),
    }

    if marked.get("move"):
        from .move import check_motion

        previous = next(r for r in s["revisions"] if r["id"] == s["active"])
        motion = check_motion(previous, item, marked["move"])
        if not motion["ok"]:
            raise ValueError("The measured tray movement differs from the requested move.")
        plan["checks"].append(motion)
        item["move"] = marked["move"]

    def append(data):
        current(data, token)
        if data["active"] != s["active"]:
            raise ValueError("Design moved. Inspect again.")
        item["published"] = time.time()
        data["revisions"].append(item)
        data["active"] = i

    change(thread, append)
    return {
        "revision": i,
        "parameters": p,
        "checks": plan["checks"],
        "passed": item["passed"],
        "limits": "Drilled frame and module placement study. Original battery assembly is a service envelope. No battery hangers, upper structure, bumper attachment, load, steering sweep, wiring, or field validation.",
    }


def pose(group):
    from ..exchange import placement

    return placement(
        [row + [n] for row, n in zip(group["rotation"], group["origin"])] + [[0, 0, 0, 1]]
    )


def assembly(item):
    import cadquery as cq

    key = item["parameters"]["vendor"]
    plan = item["plan"]
    frame = rails(plan, item["parameters"]["wall"])
    module = cq.Compound.makeCompound(parts(key))
    tray = cq.Compound.makeCompound([parts("kitbot")[i] for i in subset()])
    groups = [("rail-" + str(i), shape, cq.Location(), "#8197bd") for i, shape in enumerate(frame)]
    groups.extend([(g["id"], module, pose(g), "#37b9ae") for g in plan["modules"]])
    groups.append(("battery-bay", tray, pose(plan["battery"]), "#efa640"))
    return groups


def mount_check(p, plan, tubes):
    """Test every potentially overlapping pair with the OCC kernel. Cache identical corner tests."""
    key = p["vendor"]
    mods = source(key)["items"]
    bodies = parts(key)
    pairs = []
    hits = []
    seen = {}
    for j, g in enumerate(plan["modules"]):
        loc = pose(g)
        for k, rail in enumerate(tubes):
            b = plan["frame"][k]
            for i, row in enumerate(mods):
                a = transform(row["box"], g["rotation"], g["origin"])
                if any(min(a[h + 3], b[h + 3]) - max(a[h], b[h]) <= 0.0001 for h in range(3)):
                    continue
                pairs.append([j, k, i])
                # Opposing corners differ only by a 180 degree rigid transform.
                alias = (i, j % 2, k % 2)
                if alias not in seen:
                    raw = bodies[i].moved(loc)
                    try:
                        overlap = raw.intersect(rail)
                        seen[alias] = sum(abs(part.Volume()) for part in overlap.Solids())
                    except (ValueError, RuntimeError) as exc:
                        raise ValueError(
                            f"Could not verify module {j}, occurrence {row['id']} against rail {k}. "
                            "No revision saved. Check the module clearance at the rail end before retrying. "
                            f"Kernel reported {exc}"
                        ) from exc
                if seen[alias] > 0.01:
                    hits.append([j, k, row["id"], round(seen[alias], 3)])
    return {
        "name": "Module to rail interference",
        "ok": not hits,
        "value": len(hits),
        "detail": f"{len(pairs)} candidate pairs, {len(seen)} distinct intersection tests. {len(hits)} overlaps above 0.01 mm³. Opposite corners use symmetry. Static pose only.",
        "first_hits": hits[:10],
    }


def audit(thread, token):
    s = state(thread)
    active = next((r for r in s["revisions"] if r["id"] == s["active"]), None)
    if not active:
        raise ValueError("Build a revision first.")
    p = active["parameters"]
    test = mount_check(p, active["plan"], rails(active["plan"], p["wall"]))

    def apply(s):
        current(s, token)
        row = next(r for r in s["revisions"] if r["id"] == active["id"])
        row["audit"] = test

    change(thread, apply)
    return {"revision": active["id"], "check": test, "parameters": p}
