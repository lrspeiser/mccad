"""Serviceability of proposed cable paths. All dimensions in assembly millimetres."""

from collections import defaultdict

import cadquery as cq
import numpy as np

from .wire_supports import bbox, bed, pad_plane


def free_span(points, mounts):
    """Approximate chainage on the sampled, filleted path, including both end spans."""
    length = np.r_[0.0, np.linalg.norm(np.diff(points, axis=0), axis=1).cumsum()]
    stations = [0.0, length[-1]]
    for mount in mounts:
        point = np.asarray(mount["center_mm"])
        stations.append(length[np.linalg.norm(points - point, axis=1).argmin()])
    return round(float(np.diff(sorted(stations)).max()), 1)


def feed_test(scene, mount, added):
    # Allow a straight strip to project 20 mm from each mouth of the slot.
    # Conservative fixture test. Fingers, buckles and bent strip insertion are separate.
    plane = pad_plane(*(np.asarray(mount[k]) for k in ("base_mm", "normal", "direction")))
    probe = bed(plane, mount["width_mm"] + 40, 3.6, 1.5, 1.9)
    lo, hi = bbox(probe)
    hits = []
    for key in scene.nearby(lo, hi):
        meta = scene.tree["definitions"][scene.rows[key]["ref"]]
        if (
            not meta["valid"]
            or meta["kind"] != "Solid"
            or not probe.distance(scene.body(key)) > 0.01
        ):
            hits.append(key)
    for key, (a, b) in added.items():
        if (lo <= b).all() and (hi >= a).all() and not probe.distance(scene.added[key]) > 0.01:
            hits.append(key)
    return hits


def review(scene, report, sampled):
    groups = {d["id"]: d["group"] for d in report["devices"]}
    added = {key: bbox(body) for key, body in scene.added.items()}
    pads = defaultdict(list)
    for mount in report["mounts"]:
        try:
            mount["obstacles"] = feed_test(scene, mount, added)
        except (ValueError, RuntimeError, ArithmeticError):
            mount["obstacles"] = ["unresolved"]
        host = scene.rows[mount["host"]]
        mount["surface"] = host["names"][-1][:100]
        pads[mount["cable"]].append(mount)
    paths = []
    for route in report["routes"]:
        key = route["name"]
        mounts = pads[key]
        access = [p for p in mounts if not p["obstacles"]]
        gap = free_span(sampled[key], access) if key in sampled else None
        blocked = route.get("blocked")
        issues = route.get("review", [])
        if blocked:
            label, action = (
                "No path",
                "Open a different approach or move the endpoint, then reroute.",
            )
        elif issues:
            label, action = (
                "Check clearance",
                (
                    "Inspect the flagged body first. Repair uncertain geometry, then recheck the gap. "
                    "Move the path only if needed."
                ),
            )
        elif len(mounts) > len(access):
            label, action = (
                "Tight access",
                "Turn the slot toward open space or relocate the pad. Recheck tie access.",
            )
        elif not mounts:
            label, action = (
                "No pad found",
                "Try a removable bridge to nearby stock. Keep the release side reachable.",
            )
        else:
            label, action = (
                "Try the fit",
                "Test one removable tie point. Leave room to unplug this run independently.",
            )
        paths.append(
            {
                "cable": key,
                "group": groups.get(route["target"], route["target"])[:100],
                "status": label,
                "action": action,
                "detail": blocked or " · ".join(issues[:2]),
                "before_mm": route.get("length_mm"),
                "span_mm": gap,
                "pads": [m["name"] for m in mounts],
                "accessible": len(access),
            }
        )
    paths.sort(
        key=lambda p: (
            ["No path", "Check clearance", "Tight access", "No pad found", "Try the fit"].index(
                p["status"]
            ),
            -(p["span_mm"] or 0),
        )
    )
    report["service"] = {
        "basis": "Proposed paths only. Longest span between ends and accessible supports on the sampled curve. "
        "Straight 3.6 × 1.5 mm strip through slot with 20 mm on each side. Hand access, retention, wire slack, travel and electrical fit unverified.",
        "paths": paths,
    }


def print_samples(root, wiring, rows, shapes):
    """Use the same solid and the same local frame as the installed pad, base on Z=0."""
    from .exchange import placement

    index = {r["id"]: r for r in rows}
    for mount in wiring["mounts"]:
        name = mount["name"]
        row = index[wiring["additions"][name]]
        world = shapes[row["ref"]].moved(placement(row["matrix"]))
        frame = pad_plane(*(np.asarray(mount[k]) for k in ("base_mm", "normal", "direction")))
        part = world.moved(cq.Location(frame).inverse)
        if abs(part.BoundingBox().zmin) > 0.01 or not part.isValid():
            raise ValueError("Check support orientation before printing")
        if not part.exportStl(str(root / (name + ".stl")), tolerance=0.05, relative=False):
            raise ValueError("Could not export the support fit sample")
