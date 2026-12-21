"""Produce signed, immutable STEP review artifacts with route-by-route evidence."""

from pathlib import Path
from tempfile import TemporaryDirectory

import cadquery as cq
import numpy as np

from .assembly_edit import Insert, apply, installed, publish_revision, shape_library
from .imports import install
from .solids import extents
from .wire_supports import bbox


def screen(scene, report, samples):
    """Check likely neighbors without the interactive edit preview's 500-pair cap."""
    gaps = report["settings"]["clearance_mm"]
    accepted = {}
    fit = {
        "tested": 0,
        "overlaps": [],
        "unresolved": [],
        "truncated": False,
        "basis": "Static cable-to-product and cable-to-cable checks. Centerline samples prune distant boxes. Excludes motion, terminal fit, and attachment strength.",
    }
    for row in report["routes"]:
        if "blocked" in row:
            continue
        name = row["name"]
        wire = scene.added[name]
        pts = samples[name]
        lower, upper = bbox(wire)
        margin = row["od_mm"] * 0.5 + gaps + 3
        keys = []
        for k in scene.nearby(lower - gaps, upper + gaps):
            box = scene.rows[k]["bounds"]
            if np.any(
                ((pts > np.array(box[:3]) - margin) & (pts < np.array(box[3:]) + margin)).all(1)
            ):
                keys.append(k)
        pairs = [(k, scene.body(k)) for k in keys]
        if "start_pin" in row:
            from scipy.spatial import cKDTree

            near = cKDTree(pts)
            radii = {r["name"]: r["od_mm"] / 2 for r in report["routes"]}
        pairs.extend(
            (k, v)
            for k, (lo, hi, v) in accepted.items()
            if np.all(hi + gaps >= lower)
            and np.all(lo - gaps <= upper)
            and (
                "start_pin" not in row
                or near.query(samples[k])[0].min() < radii[k] + radii[name] + gaps + 2.5
            )
        )
        issues = []
        for key, shape in pairs:
            if key in scene.rows:
                meta = scene.tree["definitions"][scene.rows[key]["ref"]]
                if not meta["valid"] or meta["kind"] != "Solid":
                    fit["unresolved"].append([name, key])
                    issues.append("unresolved body " + key)
                    continue
            try:
                dist = wire.distance(shape)
                if not np.isfinite(dist):
                    raise ValueError("distance unavailable")
                fit["tested"] += 1
                terminal = "start_pin" in row and key in (row["source"], row["target"])
                if dist < gaps - 1e-5 and not terminal:
                    issues.append(f"{key} within {dist:.2f} mm")
                if dist < 1e-6:
                    vol = abs(wire.intersect(shape).Volume())
                    if vol > 0.0001:
                        fit["overlaps"].append({"ids": [name, key], "volume_mm3": vol})
                        if terminal:
                            issues.append("Host penetration at " + key)
            except (ValueError, RuntimeError, ArithmeticError):
                fit["unresolved"].append([name, key])
                issues.append("distance unavailable " + key)
        row["screened_pairs"] = len(pairs)
        if issues:
            row["review"] = issues
        accepted[name] = (lower, upper, wire)
    report["fit"] = fit


def publish(scene, report, request):
    tree = scene.tree
    group = cq.Assembly(name="Cable layout study")
    colors = {
        "wire": (0.2, 0.76, 0.8),
        "CAN": (0.05, 0.76, 0.79),
        "power": (0.98, 0.53, 0.12),
        "pad": (0.64, 0.76, 0.94),
    }
    for name, body in scene.added.items():
        color = colors[name.split("_")[0]]
        if name.startswith("wire_"):
            r = report["routes"][int(name[5:]) - 1]
            color = colors.get(r["kind"], color)
            if int(name[5:]) % 2 == 0:
                color = tuple(c * 0.63 for c in color)
        group.add(body, name=name, color=cq.Color(*color))
    with TemporaryDirectory() as directory:
        path = Path(directory) / "routes.step"
        group.export(str(path))
        digest = install(path)
    donor = installed(digest)
    if len(donor["instances"]) != len(scene.added) or any(
        not v["valid"] or v["kind"] != "Solid" for v in donor["definitions"].values()
    ):
        raise ValueError("Cable layout did not reopen with one valid solid per new component")
    operation = Insert(op="insert", name="Electrical routing review", donor=digest)
    records = apply(tree, [operation])
    libraries, shapes, shape = shape_library(tree["definitions"])
    for ref in tree["definitions"]:
        shape(ref)
    report["additions"] = {}
    for row in tree["instances"][-len(scene.added) :]:
        from .exchange import placement

        world = shape(row["ref"]).moved(placement(row["matrix"]))
        row["bounds"] = list(extents(world))
        name = next((s for s in reversed(row["names"]) if s in scene.added), None)
        if (
            not name
            or name in report["additions"]
            or not np.allclose(row["bounds"], extents(scene.added[name]), atol=0.01, rtol=0)
        ):
            raise ValueError("STEP changed the name or placement of an electrical component")
        report["additions"][name] = row["id"]
    summary = {
        "occurrences": len(tree["instances"]),
        "groups": len(tree["groups"]),
        "invalid_ids": [
            r["id"] for r in tree["instances"] if not tree["definitions"][r["ref"]]["valid"]
        ],
        "unmeshed_ids": [
            r["id"] for r in tree["instances"] if not tree["definitions"][r["ref"]]["triangles"]
        ],
        "fit": report["fit"],
        "operations": [{"op": "insert", "removed": 0, "affected": len(scene.added)}],
        "electrical_study": report["summary"],
    }
    report["layout_source"] = digest
    result = publish_revision(
        tree,
        request.base,
        summary,
        libraries,
        shapes,
        profile=None,
        documents={
            "edit-log.json": {
                "operations": [operation.model_dump(mode="json")],
                "effects": records,
            },
            "wire-review.json": report,
        },
    )
    return report | {
        "handle": result["handle"],
        "sha256": result["sha256"],
        "occurrences": result["matches"],
    }
