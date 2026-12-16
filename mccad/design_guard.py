"""Geometry-only screens for a design iteration. Inputs are the current solid and declared targets."""

from __future__ import annotations

import math
from itertools import pairwise

import numpy as np


def xyz(a):
    return [round(float(v), 4) for v in a]


def intervals(solid, start, direction, length):
    """Material intervals in mm on a finite segment. Test volume membership between face hits."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.TopAbs import TopAbs_IN

    d = np.array(direction, dtype=float)
    if not np.isfinite([*start, *d, length]).all() or np.linalg.norm(d) < 1e-8 or length <= 0:
        raise ValueError("Specify a finite positive segment with a nonzero direction")
    d /= np.linalg.norm(d)
    line = gp_Lin(gp_Pnt(*start), gp_Dir(*d))
    hits = IntCurvesFace_ShapeIntersector()
    hits.Load(solid.wrapped, 1e-7)
    hits.Perform(line, 0, length)
    if not hits.IsDone():
        raise ValueError("Section failed")
    cuts = sorted(
        {0.0, float(length), *(round(hits.WParameter(i), 7) for i in range(1, hits.NbPnt() + 1))}
    )
    checker = BRepClass3d_SolidClassifier(solid.wrapped)
    spans = []
    for a, b in pairwise(cuts):
        if b - a < 1e-6:
            continue
        checker.Perform(gp_Pnt(*(np.array(start) + d * ((a + b) / 2))), 1e-7)
        if checker.State() == TopAbs_IN:
            spans.append([round(a, 6), round(b, 6)])
    return spans


def _bores(solid):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_REVERSED

    groups = {}
    for face in solid.Faces():
        if face.geomType() != "CYLINDER" or face.wrapped.Orientation() != TopAbs_REVERSED:
            continue
        surface = BRepAdaptor_Surface(face.wrapped)
        c = surface.Cylinder()
        axis = np.array(c.Axis().Direction().Coord())
        if axis[np.argmax(abs(axis))] < 0:
            axis = -axis
        origin = np.array(c.Location().Coord())
        center = origin - axis * (axis @ origin)
        r = c.Radius()
        start, end = sorted(
            float(axis @ np.array(surface.Value(surface.FirstUParameter(), t).Coord()))
            for t in (surface.FirstVParameter(), surface.LastVParameter())
        )
        if r < 0.04 or end - start < 0.05:
            continue
        # STEP may split a circular wall into half cylinders. Merge only coincident stations.
        key = tuple(np.round([*center, *axis, r, start, end], 5))
        item = groups.setdefault(key, [axis, center, r, start, end, 0])
        item[5] += surface.LastUParameter() - surface.FirstUParameter()
    return [g for g in groups.values() if g[5] >= math.pi * 1.8]


def _scan(solid, threshold, limit):
    bores = sorted(_bores(solid), key=lambda b: -b[2])
    issues = []
    measured = []
    candidates = 0
    for i, (d, o, r, lo, hi, _) in enumerate(bores[:96]):
        for e, p, R, a, b, _ in bores[:i]:
            # Look at the end of a small drilling adjacent to a larger, transverse cavity.
            dot = float(d @ e)
            if abs(dot) > 0.86 or R < 1.25 * r:
                continue
            v = p - o
            t = float((d @ v - dot * (e @ v)) / (1 - dot**2))
            contact = o + t * d
            u = float(e @ (contact - p))
            if not a + 1e-4 < u < b - 1e-4:
                continue
            off = np.linalg.norm(contact - p - u * e)
            if off > R - 1e-4:
                continue
            reach = math.sqrt((R * R - off * off) / (1 - dot**2))
            # A centerline drilling can end at the large cylinder, or just short of it.
            sign = 1 if (lo + hi) * 0.5 < t else -1
            edge = lo if sign == 1 else hi
            depth = (t - edge) * sign - reach
            if depth <= 0.01 or depth > (hi - lo) + max(2 * r, threshold * 2):
                continue
            candidates += 1
            if candidates > limit:
                break
            start = o + d * edge
            length = abs(t - edge)
            spans = intervals(solid, start + sign * d * 0.001, sign * d, length - 0.001)
            wall = sum(y - x for x, y in spans)
            item = {
                "entry": xyz(start),
                "direction": xyz(sign * d),
                "diameter_mm": round(r * 2, 4),
                "bore_mm": round(R * 2, 4),
                "distance_to_bore_mm": round(depth, 4),
                "center_material_mm": round(wall, 4),
                "point": xyz(start + sign * d * depth),
            }
            measured.append(item)
            if wall < threshold or not spans:
                issues.append(dict(item, kind="open_into_bore" if not spans else "thin_partition"))
        if candidates > limit:
            break
    return issues, measured, len(bores), len(bores) > 96 or candidates > limit


def screen(shape, threshold=1.0, limit=32):
    """Conservative prompts for human verification, never a release decision."""
    if not 0 < threshold <= 1000:
        raise ValueError("Use a positive review threshold in mm")
    issues = []
    measures = []
    count = 0
    partial = False
    solids = shape.Solids()
    for i, solid in enumerate(solids[:32]):
        if len(measures) >= limit:
            partial = True
            break
        flags, samples, n, truncated = _scan(solid, threshold, limit - len(measures))
        for v in flags + samples:
            v["solid"] = i + 1
        issues += flags
        measures += samples
        count += n
        partial |= truncated
    for index, row in enumerate(issues):
        row["id"] = f"H{index + 1}"
    return {
        "issues": issues,
        "sections": measures,
        "cylinders": count,
        "partial": partial or len(solids) > 32,
        "review_below_mm": threshold,
        "scope": "Centerline sampling of round holes approaching larger transverse bores. Ports may be intentional. This does not prove minimum wall thickness or manufacturability.",
    }


def proposal(issues):
    if not issues:
        return ""
    return (
        "Check each marked connection against section views, diameter and depth callouts. "
        "If intentional, preserve it and cite the evidence. If a mounting or tapped hole has no through callout, "
        "investigate a blind cut that leaves material before the bore. Use dimensioned depth when available. "
        "If ambiguous compare options, state the assumption, and verify the revised section. "
        "Do not close functional passages merely to clear a warning."
    )


def annotate(board, bounds, issues):
    """Register measured issue sites to the three fixed orthographic projections."""
    from PIL import ImageDraw

    result = board.copy()
    pen = ImageDraw.Draw(result)
    bounds = np.array(bounds)
    center = (bounds[3:] + bounds[:3]) * 0.5
    scale = 536 / max(0.001, max(bounds[3:] - bounds[:3]))
    for k, (i, j) in enumerate(((0, 2), (1, 2), (0, 1))):
        for flag in issues[:12]:
            delta = (np.array(flag["point"]) - center) * scale
            x, y = k * 720 + 360 + delta[i], 360 - delta[j]
            pen.ellipse((x - 14, y - 14, x + 14, y + 14), outline="#da430b", width=4)
            pen.text(
                (x + 14, y - 26),
                flag["id"],
                fill="#ac3100",
                stroke_width=2,
                stroke_fill="white",
                font_size=23,
            )
    return result


def compare_view(board, drawing, crop, view, flip=False):
    """Overlay the requested CAD silhouette on a tightly cropped orthographic drawing view."""
    import cv2
    from PIL import Image

    if view not in ("XZ", "YZ", "XY") or len(crop) != 4:
        raise ValueError("Choose XZ, YZ or XY and supply [left, top, right, bottom] pixels.")
    x, y, r, b = crop
    if not (
        0 <= x < r <= drawing.width and 0 <= y < b <= drawing.height and min(r - x, b - y) >= 16
    ):
        raise ValueError(
            "Crop must lie inside the original drawing with at least 16 pixels per side"
        )
    k = ("XZ", "YZ", "XY").index(view)
    a = np.array(board.convert("RGB"))[:, k * 720 : k * 720 + 720, :]
    mask = (a[:, :, 0] < 220).astype("uint8")
    x0, y0, w, h = cv2.boundingRect(mask)
    if min(w, h) < 1:
        raise ValueError("No projected silhouette")
    mask = mask[y0 : y0 + h, x0 : x0 + w]
    if flip:
        mask = mask[:, ::-1]
    size = 900 / max(r - x, b - y)
    W, H = max(1, round(size * (r - x))), max(1, round(size * (b - y)))
    im = np.array(drawing.convert("RGB").crop(tuple(crop)).resize((W, H))).copy()
    scale = min(W / w, H / h)
    sw, sh = max(1, round(scale * w)), max(1, round(scale * h))
    fit = np.zeros((H, W), np.uint8)
    left, top = (W - sw) // 2, (H - sh) // 2
    fit[top : top + sh, left : left + sw] = cv2.resize(
        mask, (sw, sh), interpolation=cv2.INTER_NEAREST
    )
    edges = cv2.morphologyEx(fit, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).astype(bool)
    gray = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)
    ink = (gray < 155).astype(np.uint8)
    if not edges.any() or not ink.any():
        raise ValueError("Crop lacks visible edges")
    distance = cv2.distanceTransform(1 - ink, cv2.DIST_L2, 5)
    gaps = edges & (distance > 4)
    im[edges] = [0, 158, 155]
    im[gaps] = [238, 74, 22]
    return Image.fromarray(im), {
        "view": view,
        "crop": crop,
        "flip": flip,
        "unmatched_fraction": round(float(gaps.sum() / edges.sum()), 4),
        "scope": "Teal near drawing ink, orange over 4 display pixels from ink. Uniform fit to the crop. Check alignment and dimensions manually. This cannot verify scale, depth or missing interior details.",
    }
