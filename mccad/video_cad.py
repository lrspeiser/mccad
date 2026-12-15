"""Register controlled footage against a named translating occurrence of an installed STEP."""

import math

import cv2 as cv
import numpy as np

from .assembly_edit import installed, shape_library
from .packages import save


def project(h, p):
    v = h @ np.array([*p, 1.0])
    if abs(v[2]) < 1e-8:
        raise ValueError("Degenerate projection")
    return v[:2] / v[2]


def calibration(c, w, h):
    xy = np.float32([a.xy_mm for a in c.landmarks])
    px = np.float32([a.pixel for a in c.landmarks])
    if len(np.unique(px, axis=0)) != len(px) or len(np.unique(xy, axis=0)) != len(xy):
        raise ValueError("Use independent landmarks")
    if np.any(px < 0) or np.any(px >= [w, h]):
        raise ValueError("Calibration outside the frame")
    if cv.contourArea(cv.convexHull(px[:4])) < 0.02 * w * h:
        raise ValueError("Spread control points around the measured travel")
    matrix = cv.getPerspectiveTransform(px[:4], xy[:4])
    if not np.isfinite(matrix).all() or np.linalg.matrix_rank(matrix) < 3:
        raise ValueError("Degenerate calibration")
    error = max(math.dist(project(matrix, p), q) for p, q in zip(px[4:], xy[4:], strict=True))
    if error > c.max_check_error_mm:
        raise ValueError("Independent registration check failed")
    return matrix, float(error), cv.convexHull(px[:4])


def strongest(records):
    tracks = {}
    for r in records:
        if len(r["spots"]) == 1 and not r["crowded"]:
            spot = r["spots"][0]
            parts = tracks.setdefault(spot["track"], [])
            if not parts or parts[-1][-1][0] != r["i"] - 1:
                parts.append([])
            parts[-1].append((r["i"], spot["point"], r["registration_p90_px"]))
    return max((v for parts in tracks.values() for v in parts), key=len, default=[])


def check(c, records, info, root):
    import cadquery as cq

    from .exchange import placement

    matrix, error, hull = calibration(c, info["width"], info["height"])
    group = strongest(records)
    if len(group) < 5 or len(group) != len(records):
        return {
            "state": "inconclusive",
            "reason": "Need one unambiguous marker throughout the test. Trim to a complete visible stroke.",
        }
    start = np.array(c.start_marker_mm)
    delta = np.array(c.expected_delta_mm)
    length = float(np.linalg.norm(delta))
    if length <= c.tolerance_mm:
        raise ValueError("Planned travel must exceed tolerance")
    axis = delta / length
    path = []
    bounds = []
    for j, p, noise in group:
        d = noise + c.marker_uncertainty_px
        if cv.pointPolygonTest(hull, tuple(p), True) < d:
            return {"state": "inconclusive", "reason": "Marker left calibrated region."}
        q = project(matrix, p)
        bounds.append(
            max(
                math.dist(q, project(matrix, np.array(p) + [u * d, v * d]))
                for u in [-1, 1]
                for v in [-1, 1]
            )
        )
        path.append(q)
    uncertainty = float(max(bounds) + error)
    if math.dist(path[0], start) > c.tolerance_mm + uncertainty:
        return {"state": "inconclusive", "reason": "Marker does not match declared CAD start."}
    points = np.stack(path)
    travel = (points - start) @ axis
    lateral = np.linalg.norm(points - start - np.outer(travel, axis), axis=1)
    peak = int(travel.argmax())
    body = installed(c.source)
    rows = {p["id"]: p for p in body["instances"]}
    refs = [c.moving, *c.obstacles]
    if len(set(refs)) != len(refs) or not set(refs) <= rows.keys():
        raise ValueError("Identify distinct STEP occurrences in this revision")
    _, _, shape = shape_library(body["definitions"])

    def world(k):
        row = rows[k]
        if not body["definitions"][row["ref"]]["valid"]:
            raise ValueError("Resolve invalid STEP solids before checking travel")
        obj = shape(row["ref"]).moved(placement(row["matrix"]))
        if not obj.Solids():
            raise ValueError("Travel check requires a solid")
        return obj

    moving = world(c.moving)
    box = moving.BoundingBox()
    if not (box.xmin <= start[0] <= box.xmax and box.ymin <= start[1] <= box.ymax):
        raise ValueError("Start marker must project onto the mover's XY extent")
    obstacles = {k: world(k) for k in c.obstacles}

    def overlaps(obj):
        volumes = {}
        for k, other in obstacles.items():
            common = obj.intersect(other)
            if not common.isValid():
                raise ValueError("Unresolved STEP boolean")
            v = sum(abs(s.Volume()) for s in common.Solids())
            if v > 0.001:
                volumes[k] = round(v, 5)
        return volumes

    samples = []
    for alpha in np.linspace(0, 1, c.samples):
        sample = moving.translate((*list(alpha * delta), 0))
        samples.append({"travel_mm": float(alpha * length), "overlap_mm3": overlaps(sample)})
    first = next((r for r in samples if r["overlap_mm3"]), None)
    step_mm = length / (c.samples - 1)
    moved = moving.translate((*list(points[peak] - start), 0))
    for name, model in [("observed", moved), ("intended", moving.translate((*delta, 0)))]:
        p = root / f"{name}.step"
        assembly = cq.Compound.makeCompound([model, *obstacles.values()])
        cq.exporters.export(assembly, str(p))
        result = cq.importers.importStep(str(p))
        if sum(len(s.Solids()) for s in result.vals()) != len(assembly.Solids()):
            raise ValueError("Motion witness STEP lost components")
    short = length - float(travel[peak])
    if max(lateral) > c.tolerance_mm + uncertainty:
        state = "off axis"
    elif short > c.tolerance_mm + uncertainty:
        state = "short travel"
    elif -short > c.tolerance_mm + uncertainty:
        state = "overtravel"
    elif (
        abs(short) + uncertainty <= c.tolerance_mm and max(lateral) + uncertainty <= c.tolerance_mm
    ):
        state = "within tolerance"
    else:
        state = "inconclusive"
    advice = []
    if first:
        advice.append(
            "Inspect "
            + ", ".join(first["overlap_mm3"])
            + " along the intended path. Check physical stop placement and fastener protrusion, then retest an offset or relieved part."
        )
    if state == "short travel":
        advice.append(
            "Check commanded versus measured stroke at the marked endpoint. Repeat under no load before changing geometry."
        )
    if state == "off axis":
        advice.append(
            "Check guide alignment and play, then repeat the calibration in the plane of the moving marker."
        )
    save(
        root,
        "travel.json",
        {
            "source": c.source,
            "moving": c.moving,
            "planned_sweep": samples,
            "trace": [
                {"sample": r[0], "xy_mm": q.tolist(), "travel_mm": float(s)}
                for r, q, s in zip(group, path, travel, strict=True)
            ],
        },
    )
    return {
        "state": state,
        "source": c.source,
        "moving": c.moving,
        "pixel_to_xy": matrix.tolist(),
        "control_error_mm": error,
        "uncertainty_estimate_mm": uncertainty,
        "observed_mm": float(travel[peak]),
        "planned_mm": length,
        "peak_sample": group[peak][0],
        "max_lateral_mm": float(max(lateral)),
        "remaining_mm": short,
        "observed_overlap_mm3": overlaps(moved),
        "first_planned_overlap": first,
        "step_mm": step_mm,
        "advice": advice,
        "scope": "XY translation only. Marker location, scale, revision and calibration plane supplied by user. Registration error estimate excludes perspective outside this plane. Intersections are sampled with selected obstacles only. The observed endpoint is peak sampled travel.",
    }
