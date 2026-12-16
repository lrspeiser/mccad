"""Match unlabelled planar STEP hole centers; track one rigid transform per marked link."""

import math
from itertools import permutations

import cv2 as cv
import numpy as np
from scipy.spatial.distance import cdist

from .assembly_edit import installed, shape_library
from .packages import save
from .video import path
from .video_frames import frames, probe, writer
from .video_render import BG, INK, MUTED, ORANGE, TEAL, WHITE, clock, text
from .video_tracks import color_mask


def fit_map(xy, pixels):
    # Reflection of image Y is explicit, so back-side poses do not silently match.
    a = xy[:, 0] - 1j * xy[:, 1]
    b = pixels[:, 0] + 1j * pixels[:, 1]
    slope, shift = np.linalg.lstsq(np.stack([a, np.ones_like(a)], axis=1), b, rcond=None)[0]
    return np.array(
        [
            [slope.real, slope.imag, shift.real],
            [slope.imag, -slope.real, shift.imag],
            [0.0, 0.0, 1.0],
        ]
    )


def transform(m, pts):
    return np.array(pts) @ m[:2, :2].T + m[:2, 2]


def match_layout(cad, dots, radius, limit):
    if not 5 <= len(cad) <= 18:
        raise ValueError("Select a reference with 5 to 18 distinct circular features")
    if not len(cad) <= len(dots) <= 44:
        return None
    xy = np.array(cad, dtype=float)
    distances = cdist(xy, xy)
    i, j = np.unravel_index(distances.argmax(), distances.shape)
    if cv.contourArea(cv.convexHull(np.float32(xy))) < 0.025 * distances.max() ** 2:
        raise ValueError("Use a non-collinear hole pattern")
    p = np.array(dots, dtype=float)
    hits = {}
    for a, b in permutations(range(len(p)), 2):
        scale = math.dist(p[a, :2], p[b, :2]) / distances[i, j]
        if not 0.65 * radius * scale < p[a, 2] < 1.35 * radius * scale:
            continue
        m = fit_map(xy[[i, j]], p[[a, b], :2])
        dist = cdist(transform(m, xy), p[:, :2])
        idx = dist.argmin(axis=1)
        if len(set(idx)) != len(idx) or max(dist.min(axis=1)) > limit * 2.5:
            continue
        if np.max(abs(p[idx, 2] / (radius * scale) - 1)) > 0.35:
            continue
        observed = p[idx, :2]
        m = fit_map(xy, observed)
        # Predict every matched center using only the others.
        check = []
        for k in range(len(xy)):
            keep = np.arange(len(xy)) != k
            m2 = fit_map(xy[keep], observed[keep])
            check.append(math.dist(transform(m2, xy[k]), observed[k]))
        if max(check) <= limit:
            hits[tuple(idx)] = (m, max(check), observed)
    if len(hits) != 1:
        return None
    return next(iter(hits.values()))


def circles(im, cfg):
    mask = cv.inRange(cv.cvtColor(im, cv.COLOR_BGR2GRAY), 0, cfg.dark_max)
    dots = []
    for c in cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]:
        (x, y), r = cv.minEnclosingCircle(c)
        if cfg.dot_min_px <= r <= cfg.dot_max_px and cv.contourArea(c) > 0.74 * np.pi * r * r:
            dots.append([x, y, r])
    return dots


def marker(hsv, c):
    mask = color_mask(hsv, c)
    blobs = [
        cont
        for cont in cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]
        if cv.contourArea(cont) > 12
    ]
    if len(blobs) != 1:
        return None
    m = cv.moments(blobs[0])
    return [m["m10"] / m["m00"], m["m01"] / m["m00"]]


def pose(original, current, tolerance):
    a, b = np.array(original)
    c, d = np.array(current)
    if (
        abs(np.linalg.norm(a - b) - np.linalg.norm(c - d)) > tolerance
        or min(np.linalg.norm(a - b), np.linalg.norm(c - d)) < 1e-5
    ):
        return None
    theta = math.atan2(*(d - c)[::-1]) - math.atan2(*(b - a)[::-1])
    u, v = math.cos(theta), math.sin(theta)
    m = np.array([[u, -v, 0], [v, u, 0], [0.0, 0.0, 1.0]])
    m[:2, 2] = (c + d) / 2 - m[:2, :2] @ ((a + b) / 2)
    return m


def angle(m):
    return math.degrees(math.atan2(m[1, 0], m[0, 0]))


def track(cfg, root):
    import cadquery as cq

    from .exchange import placement

    clip = path(cfg.clip)
    info = probe(clip, cfg.long_edge)
    start, end = (
        (cfg.interval.start_s, cfg.interval.end_s) if cfg.interval else (0, info["duration_s"])
    )
    if end > info["duration_s"] + 0.001 or not 3 <= (end - start) * cfg.fps <= 3600:
        raise ValueError("Choose 3 to 3600 video samples")
    body = installed(cfg.source)
    library = {s["id"]: s for s in body["instances"]}
    _, _, shape = shape_library(body["definitions"])

    def solid(key):
        if key not in library:
            raise ValueError("Unknown STEP occurrence")
        row = library[key]
        part = shape(row["ref"]).moved(placement(row["matrix"]))
        if not part.Solids() or not part.isValid():
            raise ValueError("Use valid STEP solids")
        return part

    base = solid(cfg.reference)
    links = {b.name: solid(b.moving) for b in cfg.bodies}
    holes = set()
    for e in base.Edges():
        if (
            e.geomType() != "CIRCLE"
            or abs(e.radius() - cfg.hole_radius_mm) > 0.015
            or abs(e.Length() - 2 * math.pi * e.radius()) > 0.02
        ):
            continue
        if e.BoundingBox().zlen > 0.001:
            continue
        q = e.arcCenter()
        holes.add((round(q.x, 4), round(q.y, 4)))
    holes = sorted(holes)
    for b in cfg.bodies:
        bounds = links[b.name].BoundingBox()
        if any(
            not (bounds.xmin <= x <= bounds.xmax and bounds.ymin <= y <= bounds.ymax)
            for x, y in b.marks_mm
        ):
            raise ValueError("Place reference marks on the part's XY extent")
    records = []
    best = None
    fixed = None
    with writer(root / "rig.mp4", 1440, 800, cfg.fps) as out:
        for i, img in enumerate(frames(clip, info, start, end - start, cfg.fps)):
            matched = match_layout(
                holes, circles(img, cfg), cfg.hole_radius_mm, cfg.registration_error_px
            )
            r = {"t": start + i / cfg.fps, "bodies": {}}
            im = img.copy()
            if matched:
                m, residual, px = matched
                r.update(world_to_image=m.tolist(), check_px=residual)
                if fixed is None:
                    fixed = px
                hsv = cv.cvtColor(img, cv.COLOR_BGR2HSV)
                for x, y in np.int32(np.round(px)):
                    cv.circle(im, (x, y), 13, TEAL, 2, cv.LINE_AA)
                poses = {}
                for b in cfg.bodies:
                    marks = [marker(hsv, c) for c in b.markers]
                    if (
                        None in marks
                        or math.dist(*marks) < 12
                        or b.parent
                        and b.parent not in poses
                    ):
                        continue
                    loc = transform(np.linalg.inv(m), marks)
                    matrix = pose(b.marks_mm, loc, cfg.pair_error_mm)
                    if matrix is None:
                        continue
                    poses[b.name] = matrix
                    relative = np.linalg.inv(poses[b.parent]) @ matrix if b.parent else matrix
                    center = loc.mean(axis=0)
                    r["bodies"][b.name] = {
                        "center_mm": center.tolist(),
                        "yaw_deg": angle(matrix),
                        "relative_deg": angle(relative),
                        "world_transform": matrix.tolist(),
                        "parent_transform": relative.tolist(),
                        "marks_px": marks,
                    }
                    a, z = np.int32(np.round(marks))
                    cv.arrowedLine(im, a, z, INK, 3, cv.LINE_AA, tipLength=0.09)
                if len(poses) == len(links):
                    score = sum(abs(q["relative_deg"]) for q in r["bodies"].values())
                    if best is None or score > best[0]:
                        best = (score, i, poses)
            records.append(r)
            canvas = np.full((800, 1440, 3), BG, np.uint8)
            canvas[:124] = INK
            text(
                canvas,
                "Outpace    /    STEP REGISTRATION + LINK MOTION",
                36,
                54,
                30,
                WHITE,
                1180,
                True,
            )
            text(
                canvas,
                "Matched circular datums    /    relative angles in the parent frame",
                36,
                98,
                21,
                (175, 221, 204),
                1230,
            )
            text(canvas, clock(r["t"]), 1190, 75, 30, WHITE, 210, True)
            h, w = im.shape[:2]
            factor = min(926 / w, 630 / h)
            im = cv.resize(im, (round(w * factor), round(h * factor)))
            h, w = im.shape[:2]
            x = (950 - w) // 2
            y = 140 + (630 - h) // 2
            canvas[y : y + h, x : x + w] = im
            text(
                canvas,
                f"{len(holes)} matched   /   {residual:.2f} px check"
                if matched
                else "Reference unresolved",
                976,
                206,
                24,
                TEAL if matched else ORANGE,
                440,
                True,
            )
            for j, b in enumerate(cfg.bodies):
                y = 275 + 93 * j
                q = r["bodies"].get(b.name)
                text(canvas, b.name, y=y, x=978, size=23, color=INK, bold=True, limit=405)
                label = (
                    f"{q['relative_deg']:+.1f} deg    /    X {q['center_mm'][0]:.1f}   Y {q['center_mm'][1]:.1f} mm"
                    if q
                    else "Measurement unavailable"
                )
                text(canvas, label, 978, y + 38, 22, TEAL if q else ORANGE, 426)
            text(canvas, "Planar XY + yaw    /    no depth inference", 978, 759, 19, MUTED, 420)
            out.write(canvas.tobytes())
    if abs(len(records) - (end - start) * cfg.fps) > 1.05:
        raise ValueError("Incomplete video")
    probe(root / "rig.mp4", 1440)
    if best:
        _, _index, poses = best
        observed = [base]
        for k, p in poses.items():
            part = (
                links[k]
                .rotate((0, 0, 0), (0, 0, 1), angle(p))
                .translate((float(p[0, 2]), float(p[1, 2]), 0))
            )
            observed.append(part)
        target = root / "observed.step"
        model = cq.Compound.makeCompound(observed)
        cq.exporters.export(model, str(target))
        witness = cq.importers.importStep(str(target)).val()
        if not witness.isValid() or len(witness.Solids()) != len(model.Solids()):
            raise ValueError("Pose readback failed")
    save(root, "poses.json", records)
    save(root, "info.json", info | {"start_s": start, "end_s": end, "fps": cfg.fps})
    save(
        root,
        "datums.json",
        {"cad_mm": holes, "first_px": fixed.tolist() if fixed is not None else None},
    )
    counts = {b.name: sum(b.name in r["bodies"] for r in records) for b in cfg.bodies}
    residuals = [r["check_px"] for r in records if "check_px" in r]
    return {
        "samples": len(records),
        "registered": len(residuals),
        "max_check_px": max(residuals, default=None),
        "datums": len(holes),
        "tracked": counts,
        "pose_sample": best[1] if best else None,
        "state": "complete"
        if min(counts.values()) == len(records)
        else "partial"
        if best
        else "inconclusive",
        "scope": "Frontoparallel planar pose. Registration requires a unique fixed pattern in each frame. Angles wrap at 180 degrees. No interpolation through marker loss.",
    }
