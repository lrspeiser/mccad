"""Isolated full-detail STEP worker. The installed vendor revision is the only import."""

import json
import sys
from pathlib import Path

import cadquery as cq
import numpy as np

from .packages import save, sha
from .solids import extents, location, orthogonal_extents
from .swerve import HOLES, PLATE, SCREW, Z, axes
from .swerve_stock import catalog
from .wcp import verified


def module(configuration="x2"):
    raw = cq.importers.importStep(str(verified(configuration))).val().Solids()
    expected, motors = (97, (33, 39)) if configuration == "x2i" else (90, (24, 30))
    if len(raw) != expected:
        raise ValueError("WCP STEP structure changed")
    # The public motors each include thirteen tiny disjoint inner shells. OCCT flags
    # the resulting solid as EnclosedRegion / SubshapeNotInShape. Keep the skin.
    changes = []
    for i in motors:
        old = raw[i]
        if len(old.Shells()) != 14:
            raise ValueError("unexpected X60 shell structure")
        body = cq.Solid.makeSolid(max(old.Shells(), key=lambda s: s.Area()))
        delta = body.Volume() - old.Volume()
        if abs(delta) > 80 or not np.allclose(extents(body), extents(old), atol=1e-5, rtol=0):
            raise ValueError("motor exterior changed")
        raw[i] = body
        changes.append({"index": i, "volume_change_mm3": delta, "omitted_inner_shells": 13})
    if not all(s.isValid() for s in raw):
        raise ValueError("invalid vendor geometry after simplifying motors")
    return raw, changes


def tap_centers(plate):
    points = set()
    bounds = extents(plate)
    for f in plate.Faces():
        if f.geomType() != "CYLINDER":
            continue
        cyl = f._geomAdaptor().Cylinder()
        x, y, _ = cyl.Location().Coord()
        if abs(cyl.Radius() - 2.0193) < 0.001 and abs(cyl.Axis().Direction().Z()) > 0.99999:
            lo, hi = extents(f)[2::3]
            # Two outer rows are distinct from tapped holes inside the gearbox.
            edge = min(
                abs(x - bounds[0]), abs(x - bounds[3]), abs(y - bounds[1]), abs(y - bounds[4])
            )
            if (
                abs(edge - 6.35) < 0.001
                and abs(lo - (Z - 2 * PLATE)) < 0.001
                and abs(hi - Z) < 0.001
            ):
                points.add((round(x, 3), round(y, 3)))
    if len(points) != 10:
        raise ValueError(f"WCP-1704 mounting bores: {len(points)}")
    return points


def interference(frame, raw, poses):
    # Bounding boxes only cull disjoint pairs. Every remaining interface uses a solid Boolean.
    frame_bounds = [np.array(extents(s)) for s in frame]
    module_bounds = [extents(s) for s in raw]
    checks = 0
    tapped = 0
    collisions = []
    taps = []
    for key, pose in poses.items():
        loc = location(pose)
        solids = [s.moved(loc) for s in raw]
        points = tap_centers(solids[0])
        taps.extend(points)
        for i, s in enumerate(solids):
            b = orthogonal_extents(module_bounds[i], pose["rotation"], pose["origin"])
            for j, a in enumerate(frame_bounds):
                if np.any(a[3:] <= b[:3] + 1e-5) or np.any(b[3:] <= a[:3] + 1e-5):
                    continue
                center = tuple(np.round((a[3:5] + a[:2]) / 2, 3))
                engagement = i == 0 and center in points
                checks += 1
                common = s.intersect(frame[j])
                v = sum(abs(x.Volume()) for x in common.Solids())
                if not common.isValid():
                    raise ValueError("unresolved frame to module intersection")
                if engagement:
                    # Unmodeled male thread vs minor diameter of the female thread.
                    expected = np.pi * ((SCREW / 2) ** 2 - 2.0193**2) * PLATE * 2
                    if abs(v - expected) > 0.01:
                        raise ValueError(f"Unexpected tapped overlap: {v} vs {expected}")
                    tapped += 1
                elif v > 1e-5:
                    collisions.append({"corner": key, "body": i, "frame_index": j, "volume_mm3": v})
    if tapped != 40 or len(set(taps)) != 40:
        raise ValueError("incorrect threaded interfaces")
    return {
        "booleans": checks,
        "thread_overlaps": tapped,
        "mount_centers_mm": sorted(taps),
        "unexpected": collisions,
    }


def sweep_bound(raw, configuration="x2"):
    # Enclose every body protruding below the fixed plate in 16 supporting half-planes.
    # The furthest point in the circumscribed regular polygon lies at h / cos(pi/16).
    # X2i motors are fixed to the frame. They are included in the static Boolean check.
    fixed_motors = set(range(30, 42)) if configuration == "x2i" else set()
    below = [
        solid
        for index, solid in enumerate(raw[1:], start=1)
        if index not in fixed_motors and extents(solid)[1] < -PLATE - 1e-5
    ]
    lower = cq.Compound.makeCompound(below)
    supports = []
    for i in range(4):
        b = extents(lower.moved(cq.Location((0, 0, 0), (0, 1, 0), i * 22.5)))
        supports.extend([-b[0], b[3], -b[2], b[5]])
    radius = max(supports) / np.cos(np.pi / 16)
    inner_tip = 3 * 25.4 - SCREW / 2
    return {
        "sweep_radius_bound_mm": radius,
        "sweep_clearance_mm": inner_tip - radius,
        "swept_bodies": len(below),
        "radial_supports_mm": supports,
        "sweep_scope": "Under-plate bodies rotating about azimuth vs projecting screw shanks. 16 support directions. Nominal geometry and rigid wheel at the supplied roll angle.",
    }


def export(root):
    design = json.loads((root / "design.json").read_text())
    plan = json.loads((root / "plan.json").read_text())
    poses = axes(design)
    frame = cq.importers.importStep(str(root / "assembly.step")).val()
    configuration = design.get("module", "x2")
    snapshot = catalog(configuration)
    sku = "WCP-1702" if configuration == "x2i" else "WCP-1701"
    raw, changes = module(configuration)
    vendor = cq.Compound.makeCompound(raw)
    if sorted(tap_centers(raw[0].moved(location(poses["rl"])))) != sorted(HOLES):
        raise ValueError("vendor pattern mismatch")
    result = interference(frame.Solids(), raw, poses) | sweep_bound(raw, configuration)
    if design.get("outfit"):
        # The entire volume of each part reaching below the fixed plate is
        # included, even if its closest feature is above the rotating region.
        lower = [(s, extents(s)) for s in frame.Solids()]
        lower = [(s, b) for s, b in lower if b[2] < Z - 2 * PLATE - 1e-5]
        distances = {}
        for corner, pose in poses.items():
            x, y, _ = pose["origin"]
            axis = cq.Edge.makeLine((x, y, -500), (x, y, 500))
            ordered = sorted(
                (
                    (
                        float(np.hypot(max(b[0] - x, 0, x - b[3]), max(b[1] - y, 0, y - b[4]))),
                        i,
                    )
                    for i, (_, b) in enumerate(lower)
                )
            )
            best = float("inf")
            for gap, i in ordered:
                if gap > best + 1e-7:
                    break
                best = min(best, lower[i][0].distance(axis))
            distances[corner] = best
        result.update(
            frame_underplate_count=len(lower),
            nearest_radial_mm=distances,
            sweep_clearance_mm=min(distances.values()) - result["sweep_radius_bound_mm"],
            sweep_scope="16-direction swept radial bound at nominal wheel roll vs all modeled solids extending below the fixed plate. No harness or tire deformation.",
        )
    assembly = cq.Assembly(name=f"McCAD-{configuration.upper()}")
    parts = {
        k: cq.importers.importStep(str(root / f"part-{k}.step")).val()
        for k in plan["model"]["parts"]
    }
    for k, occ in plan["model"]["occurrences"].items():
        assembly.add(parts[occ["part"]], name=k, loc=location(plan["placements"][k]))
    for key, pose in poses.items():
        assembly.add(vendor, name=sku + "-" + key, loc=location(pose))
    out = root / "drivetrain.step"
    assembly.export(str(out))
    if design.get("payload") or configuration == "x2i":
        from .robot_assets import generate

        generate(root, plan, parts, raw, poses)
    save(
        root,
        "vendor-fit.json",
        dict(
            **result,
            source=snapshot["cad"],
            source_sha256=snapshot["sha256"],
            configuration=configuration,
            vendor_solids_per_module=len(raw),
            motor_simplifications=changes,
            file_sha256=sha(out),
            poses=poses,
            scope="Imported frame vs module solids at the shown pose. Ten shank to female minor diameter overlaps per corner are intentional. Internal WCP interfaces, harnesses and operation are outside this check.",
        ),
    )


def readback(root):
    out = root / "drivetrain.step"
    report = json.loads((root / "vendor-fit.json").read_text())
    if report["file_sha256"] != sha(out):
        raise ValueError("changed STEP")
    solids = cq.importers.importStep(str(out)).val().Solids()
    expected = 4 * report["vendor_solids_per_module"] + len(
        json.loads((root / "plan.json").read_text())["placements"]
    )
    if len(solids) != expected or not all(s.isValid() for s in solids):
        raise ValueError(
            f"drivetrain STEP readback: {len(solids)} bodies, invalid {[i for i, s in enumerate(solids) if not s.isValid()]}"
        )
    taps = []
    for s in solids:
        if abs(s.Volume() - 57705) < 1:
            taps.extend(tap_centers(s))
    if sorted(taps) != [tuple(x) for x in report["mount_centers_mm"]]:
        raise ValueError("module positions changed during export")
    report["step_verified_solids"] = len(solids)
    save(root, "vendor-fit.json", report)


if __name__ == "__main__":
    (export if sys.argv[2] == "export" else readback)(Path(sys.argv[1]))
