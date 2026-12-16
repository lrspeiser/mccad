"""Triangulation of one identified marker in registered, rectified images."""

import csv
import math
from collections import Counter
from itertools import combinations

import numpy as np

from .experiments import upstream
from .packages import save


def camera(projection):
    p = np.asarray(projection, dtype=float)
    if not np.isfinite(p).all() or np.max(abs(p)) > 1e12 or np.linalg.cond(p[:, :3]) > 1e9:
        raise ValueError("Use a calibrated perspective camera matrix")
    p = p / np.linalg.norm(p[2, :3])
    return p, np.linalg.solve(p[:, :3], -p[:, 3])


def triangulate(cameras, points, tolerance, angle):
    uses = [i for i, z in enumerate(points) if z is not None]
    if len(uses) < 2:
        return {"reason": "insufficient views"}
    rows = np.vstack([cameras[i][0][:2] - np.outer(points[i], cameras[i][0][2]) for i in uses])
    xyz, _, rank, _ = np.linalg.lstsq(rows[:, :3], -rows[:, 3], rcond=1e-10)
    if rank != 3 or not np.isfinite(xyz).all():
        return {"reason": "degenerate rays"}
    errors = []
    rays = []
    for i in uses:
        p, c = cameras[i]
        q = p @ np.r_[xyz, 1.0]
        if q[2] <= 1e-8:
            return {"reason": "behind camera"}
        errors.append(float(np.linalg.norm(q[:2] / q[2] - points[i])))
        rays.append((xyz - c) / np.linalg.norm(xyz - c))
    separation = math.degrees(
        math.acos(min(1.0, min(abs(a @ b) for a, b in combinations(rays, 2))))
    )
    detail = {"max_error_px": max(errors), "angle_deg": separation}
    if separation < angle:
        return detail | {"reason": "weak baseline"}
    if max(errors) > tolerance:
        return detail | {"reason": "reprojection"}
    return detail | {"xyz_mm": xyz.tolist()}


def follow(cfg):
    sources = set()
    cams = []
    streams = []
    for v in cfg.views:
        _, read = upstream(v.handle, {"video-track"})
        digest = read("request.json")["clip"]["sha256"]
        cam = camera(v.projection)
        if digest in sources or any(np.linalg.norm(c[1] - cam[1]) < 1e-6 for c in cams):
            raise ValueError("Use distinct recordings and camera centers")
        sources.add(digest)
        cams.append(cam)
        info = read("info.json")
        spots = []
        for r in read("observations.json"):
            matches = [p["point"] for p in r["spots"] if v.track is None or p["track"] == v.track]
            spots.append(
                matches[0] if len(matches) == 1 and not r["crowded"] and "matrix" in r else None
            )
        streams.append(
            (info["start_s"] + v.offset_s, info["fps"], spots, [info["width"], info["height"]])
        )
    rows = []
    # The first camera supplies clock ticks even where its own marker is hidden.
    origin, fps, first, _ = streams[0]
    for i in range(len(first)):
        t = origin + i / fps
        points = []
        skews = []
        for offset, rate, spots, _ in streams:
            j = round((t - offset) * rate)
            skew = j / rate + offset - t
            point = (
                spots[j]
                if 0 <= j < len(spots) and abs(skew) <= cfg.time_tolerance_s + 1e-9
                else None
            )
            points.append(point)
            skews.append(skew if point is not None else None)
        if np.ptp([s for s in skews if s is not None] or [0]) > cfg.time_tolerance_s + 1e-9:
            result = {"reason": "time skew"}
        else:
            result = triangulate(cams, points, cfg.reprojection_px, cfg.min_angle_deg)
        rows.append(dict(t_s=t, points=points, offsets_s=skews, **result))
    return rows, fps, [s[3] for s in streams]


def movie(root, rows, fps, sizes):
    import cv2 as cv

    from .spatial_movie import BG, INK, MUTED, ORANGE, TEAL, WHITE, label
    from .video_frames import probe, writer

    valid = np.array([r["xyz_mm"] for r in rows if "xyz_mm" in r])
    span = max(5.0, np.ptp(valid, axis=0).max())
    center = (valid.max(axis=0) + valid.min(axis=0)) * 0.5

    def project(xyz):
        a, b, c = (np.asarray(xyz) - center) / span
        return round(915 + 370 * a - 229 * c), round(401 + 244 * b + 78 * a + 96 * c)

    # Keep the range and grid fixed so that occlusion does not move the plotted trajectory.
    base = np.full((754, 1380, 3), BG, np.uint8)
    base[:88] = INK
    label(base, "Outpace     /     MULTI-CAMERA TRACK", 32, 55, 32, WHITE, 855)
    label(base, "Aligned image points", 37, 139, 25)
    label(base, "Reconstructed position     /     mm", 599, 139, 25, INK, 710)
    for q in np.linspace(-0.5, 0.5, 9):
        for a, b in [((-0.5, 0.5, q), (0.5, 0.5, q)), ((q, 0.5, -0.5), (q, 0.5, 0.5))]:
            cv.line(
                base,
                project(center + span * np.array(a)),
                project(center + span * np.array(b)),
                (195, 195, 185),
                1,
                cv.LINE_AA,
            )
    for x, k in zip(np.eye(3), "XYZ", strict=True):
        a = project(center - 0.5 * span)
        b = project(center + span * (x - 0.5))
        cv.arrowedLine(base, a, b, MUTED, 2, cv.LINE_AA, tipLength=0.04)
        label(base, k, b[0] - 10, b[1] - 10, 18, MUTED, 32)
    tracks = [None] * len(sizes)
    prev = None
    with writer(root / "stereo.mp4", 1380, 754, fps) as enc:
        for i, r in enumerate(rows[: fps * 25]):
            pts = []
            for j, (point, (w, h)) in enumerate(zip(r["points"], sizes, strict=True)):
                dh = 531 // len(sizes)
                scale = min(367 / w, (dh - 9) / h)
                ox, oy = round(283 - w * scale / 2), round(155 + j * dh + (dh - h * scale) / 2)
                if i == 0:
                    cv.rectangle(
                        base, (ox, oy), (round(ox + w * scale), round(oy + h * scale)), WHITE, -1
                    )
                    label(base, chr(65 + j), 37, round(155 + (j + 0.54) * dh), 24)
                p = (
                    None
                    if point is None
                    else (round(ox + point[0] * scale), round(oy + point[1] * scale))
                )
                if p and tracks[j]:
                    cv.line(base, tracks[j], p, MUTED, 2, cv.LINE_AA)
                tracks[j] = p
                pts.append((p, round(155 + (j + 0.54) * dh)))
            pos = project(r["xyz_mm"]) if "xyz_mm" in r else None
            if prev and pos:
                cv.line(base, prev, pos, TEAL, 4, cv.LINE_AA)
            prev = pos
            board = base.copy()
            for p, baseline in pts:
                if p:
                    cv.circle(board, p, 8, TEAL, -1, cv.LINE_AA)
                else:
                    label(board, "unseen", 472, baseline, 17, ORANGE, 95)
            label(board, f"{r['t_s']:.2f} s", 1150, 56, 28, WHITE, 216)
            if pos:
                cv.circle(board, pos, 11, ORANGE, -1, cv.LINE_AA)
                label(
                    board,
                    "    ".join(f"{k}   {v:+.1f}" for k, v in zip("XYZ", r["xyz_mm"], strict=True)),
                    609,
                    682,
                    27,
                    TEAL,
                    749,
                )
            else:
                label(board, "Unknown    /    " + r["reason"], 609, 682, 27, ORANGE, 749)
            label(
                board,
                "Only observed positions are drawn. Gaps are left open.",
                38,
                732,
                19,
                MUTED,
                1190,
            )
            enc.write(board.tobytes())
    probe(root / "stereo.mp4", 1380)


def reconstruct(cfg, root):
    rows, fps, sizes = follow(cfg)
    good = [r for r in rows if "xyz_mm" in r]
    save(root, "trajectory.json", rows)
    with (root / "xyz.csv").open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["common_s", "x_mm", "y_mm", "z_mm", "max_error_px", "angle_deg", "unknown"])
        out.writerows(
            [
                r["t_s"],
                *r.get("xyz_mm", [""] * 3),
                r.get("max_error_px"),
                r.get("angle_deg"),
                r.get("reason"),
            ]
            for r in rows
        )
    if good:
        movie(root, rows, fps, sizes)
    return {
        "samples": len(rows),
        "reconstructed": len(good),
        "unknown": dict(Counter(r["reason"] for r in rows if "reason" in r)),
        "views": len(sizes),
        "peak_error_px": max((r["max_error_px"] for r in good), default=None),
        "scope": "One common marker. Assumes rectified images, projection matrices in registered image coordinates and verified clock offsets. Residuals measure image consistency only. Video shows the first 25 seconds at most.",
    }
