"""Convert bounded raster silhouettes into named CAD features."""

import hashlib
import math

import numpy as np
from PIL import Image
from scipy import ndimage
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize

from .revisions import Custom, prepare


def component(mask):
    labels, n = ndimage.label(mask)
    areas = np.bincount(labels.ravel())[1:]
    if not n or areas.max() < 32:
        raise ValueError("No closed object found. Try a plain background or adjust the threshold.")
    return labels == areas.argmax() + 1, int(
        np.count_nonzero(areas > max(20, areas.max() * 0.02))
    ) - 1


def enclosed(mask):
    holes = ndimage.binary_fill_holes(mask) & ~mask
    labels, n = ndimage.label(holes)
    if not n:
        return []
    sizes = np.bincount(labels.ravel())
    ids = np.flatnonzero(sizes[1:] >= 12) + 1
    if len(ids) > 16:
        raise ValueError("More than 16 openings. Remove texture or trace the exterior only.")
    return [labels == i for i in ids]


def segment(request, image):
    im = np.array(image)
    if request.drawing:
        mask = im >= 128
        method = "drawing"
        limit = 128
    else:
        rgb = im[:, :, :3].astype(np.float32)
        method = request.foreground
        if method == "auto" and np.mean(im[:, :, 3] < 32) > 0.08:
            method = "alpha"
        if method == "auto":
            border = np.vstack((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]))
            bg = np.median(border, axis=0)
            distance = np.max(abs(rgb - bg), axis=2)
            limit = request.threshold or float(
                np.clip(3 * np.percentile(np.max(abs(border - bg), axis=1), 80) + 8, 16, 100)
            )
            mask = distance >= limit
        elif method == "alpha":
            limit = request.threshold or 128
            mask = im[:, :, 3] >= limit
        else:
            light = image.convert("L")
            limit = request.threshold or 155
            mask = np.asarray(light) >= limit if method == "light" else np.asarray(light) <= limit
        mask = ndimage.binary_closing(np.pad(mask, 2), iterations=2)[2:-2, 2:-2]
    main, extra = component(mask)
    exterior = ndimage.binary_fill_holes(main)
    if method == "ink" or (method == "auto" and main.sum() < 0.24 * exterior.sum()):
        method = "ink"
        if main.sum() > 0.8 * exterior.sum():
            raise ValueError("Close the outside pen line or use a filled silhouette")
        inner = ndimage.binary_fill_holes(mask & ~main & exterior)
        extra = int(np.count_nonzero(mask & ~exterior) > 20)
        mask = exterior & ~inner
    elif request.mode != "proposal":
        mask = main
    else:
        labels, _ = ndimage.label(mask)
        mask = mask & (np.bincount(labels.ravel())[labels] >= 12)
        extra = 0
    full = ndimage.binary_fill_holes(mask)
    ignored = 0
    if not request.keep_holes:
        labels, _ = ndimage.label(full & ~mask)
        ignored = int(np.count_nonzero(np.bincount(labels.ravel())[1:] >= 12))
    else:
        voids = enclosed(mask)
        for hole in voids:
            full[hole] = False
    y, x = np.nonzero(full)
    left, top, right, bottom = int(x.min()), int(y.min()), int(x.max() + 1), int(y.max() + 1)
    if min(right - left, bottom - top) < 10 or full.mean() > 0.97:
        raise ValueError("Object too small or no background. Leave a visible border.")
    return full[top:bottom, left:right], {
        "method": method,
        "threshold": limit,
        "crop_px": [left, top, right, bottom],
        "border_contact": bool(
            left == 0 or top == 0 or right == image.width or bottom == image.height
        ),
        "additional_regions": extra,
        "ignored_openings": ignored,
    }


def contour(mask):
    # Exact pixel cell boundary without relying on ordering of disconnected runs.
    verts = []
    for axis in (0, 1):
        a = np.diff(
            np.pad(mask.astype(np.int8), ((1, 1), (0, 0)) if axis == 0 else ((0, 0), (1, 1))),
            axis=axis,
        )
        rows, cols = np.nonzero(a)
        if len(rows) > 24000:
            raise ValueError("Too much edge detail. Use a cleaner outline.")
        verts.extend(
            [
                ((x, y), (x + 1 - axis, y + axis))
                for x, y in zip(cols.tolist(), rows.tolist(), strict=True)
            ]
        )
    polygon = max(polygonize(verts), key=lambda p: p.area)
    # Start on a real extreme corner instead of a random point on a straight edge.
    points = list(polygon.exterior.coords)[:-1]
    first = min(range(len(points)), key=lambda i: (points[i][1], points[i][0]))
    return Polygon(points[first:] + points[:first])


def clean(coords):
    pts = []
    for x, y in coords:
        pt = [round(x, 3), round(y, 3)]
        if not pts or pts[-1] != pt:
            pts.append(pt)
    if len(pts) > 1 and pts[-1] == pts[0]:
        pts.pop()
    if len(pts) < 3 or not Polygon(pts).is_valid:
        raise ValueError("Rounded outline is ambiguous. Increase scale or simplify.")
    return pts


def feature(poly, scale, height, z, tol):
    x, y, w, h = poly.bounds
    w -= x
    h -= y
    cx, cy = x + w / 2, y + h / 2
    common = {"height": height}
    if 0.95 <= w / h <= 1.05 and abs(4 * poly.area / (math.pi * w * h) - 1) < 0.045:
        radii = np.hypot(*(np.array(poly.exterior.coords) - [cx, cy]).T)
        if radii.std() < max(0.7, 0.014 * w):
            return dict(
                op="cylinder",
                origin=[round(cx * scale, 3), round(cy * scale, 3), z],
                radius=round((w + h) * scale / 4, 3),
                **common,
            )
    if math.isclose(poly.area, w * h, abs_tol=1e-6):
        return dict(
            op="rectangle_extrude",
            origin=[round(x * scale, 3), round(y * scale, 3), z],
            size=[round(w * scale, 3), round(h * scale, 3)],
            **common,
        )
    contour = poly.simplify(tol, preserve_topology=True)
    if len(contour.exterior.coords) > 257:
        raise ValueError("Outline exceeds 256 points. Increase simplify_px or crop.")
    pts = clean([(x * scale, y * scale) for x, y in contour.exterior.coords])
    if len(pts) > 64:
        return dict(op="extrude", profile=pts, z=z, **common)
    names = [f"p{i}" for i in range(len(pts))]
    segments = [
        {"kind": "line", "start": a, "end": b}
        for a, b in zip(names, names[1:] + names[:1], strict=True)
    ]
    locks = {
        name + "_" + axis: {"kind": axis, "point": name, "value": v}
        for name, p in zip(names, pts, strict=True)
        for axis, v in zip("xy", p, strict=True)
    }
    return dict(
        op="sketch_extrude",
        path={"points": names, "segments": segments, "constraints": locks},
        z=z,
        **common,
    )


def reference_id(req):
    return req.attachment or hashlib.sha256(req.drawing.model_dump_json().encode()).hexdigest()


def paired_features(top, front, s, t, tol):
    # Intersect the two orthographic prisms. Their extrusion lengths extend
    # outside the opposing silhouette so coincident caps do not erase details.
    result = {}
    length = round(top.shape[0] * s, 3)
    height = round(front.shape[0] * t, 3)

    def side(mask):
        poly = contour(mask)
        simple = poly.simplify(tol, preserve_topology=True)
        points = clean([(x * t, z * t) for x, z in simple.exterior.coords])
        if len(points) > 256:
            raise ValueError("Simplify the front outline to 256 points or fewer")
        return {"op": "extrude_xz", "profile": points, "y": -1, "height": round(length + 2, 3)}

    def plan(mask):
        return feature(contour(mask), s, round(height + 2, 3), -1, tol)

    inverted = front[::-1, :]
    upright = top[::-1, :]
    result["plan"] = plan(ndimage.binary_fill_holes(upright))
    result["elevation"] = side(ndimage.binary_fill_holes(inverted))
    result["envelope"] = {"op": "intersect", "left": "plan", "right": "elevation"}
    body = "envelope"
    for label, mask, make in (("plan", upright, plan), ("front", inverted, side)):
        for i, hole in enumerate(enclosed(mask), 1):
            tool = f"{label}_hole_{i}"
            result[tool] = make(hole)
            if label == "front":
                circle = feature(contour(hole), t, round(length + 2, 3), -1, tol)
                if circle["op"] == "cylinder":
                    x, z, _ = circle["origin"]
                    result[tool] = circle | {"op": "cylinder_y", "origin": [x, -1, z]}
            cut = f"cut_{label}_{i}"
            result[cut] = {"op": "cut", "stock": body, "tool": tool}
            body = cut
    return result, body


def constrain_side(features, body, mask, scale, width, tol):
    def extrude(part):
        path = contour(part).simplify(tol, preserve_topology=True)
        points = clean([(y * scale, z * scale) for y, z in path.exterior.coords])
        if len(points) > 256:
            raise ValueError("Simplify the right silhouette to 256 points or fewer")
        return {"op": "extrude_yz", "profile": points, "x": -1, "height": round(width + 2, 3)}

    upright = mask[::-1, :]
    features["side"] = extrude(ndimage.binary_fill_holes(upright))
    features["visual_hull"] = {"op": "intersect", "left": body, "right": "side"}
    body = "visual_hull"
    for i, hole in enumerate(enclosed(upright), 1):
        key = f"side_hole_{i}"
        features[key] = extrude(hole)
        features["cut_" + key] = {"op": "cut", "stock": body, "tool": key}
        body = "cut_" + key
    return body


def reconstruct(req, img, second=None, third=None):
    mask, meta = segment(req, img)
    h, w = mask.shape
    width = req.width_mm or 100.0
    s = width / w
    if h * s > 4999:
        raise ValueError("Scale the visible height below 4999 mm.")
    thickness = req.thickness_mm or 5.0
    features = {}
    rules = {}
    assumptions = []
    if not req.width_mm:
        assumptions.append("Unscaled draft at 100 mm projected width")
    if meta["additional_regions"]:
        assumptions.append("Extra foreground regions were excluded")
    if meta["ignored_openings"]:
        assumptions.append("Interior markings intentionally filled")
    view = req.view
    masks = [mask]
    if second:
        front_req, image = second
        front, front_meta = segment(front_req, image)
        t = width / front.shape[1]
        if front.shape[0] * t > 4998 or h * s > 4998:
            raise ValueError("Scale both views below 4998 mm")
        front_meta.update(reference=reference_id(front_req), view="front", mm_per_pixel=t)
        meta["front"] = front_meta
        masks.append(front)
        assumptions.append("Top and front views span the same width, with aligned left edges")
        if front_meta["ignored_openings"]:
            assumptions.append("Interior front markings intentionally filled")
    if third:
        side_req, image = third
        right, side_meta = segment(side_req, image)
        u = h * s / right.shape[1]
        if right.shape[0] * u > 4998:
            raise ValueError("Check the right view dimensions")
        side_meta.update(reference=reference_id(side_req), view="right", mm_per_pixel=u)
        meta["right"] = side_meta
        masks.append(right)
        assumptions.append("Right side spans the depth of the plan, with +Y to the right and Z up")
        if side_meta["ignored_openings"]:
            assumptions.append("Interior right markings intentionally filled")
    if req.mode == "paired":
        features, body = paired_features(mask, front, s, t, req.simplify_px)
        if third:
            body = constrain_side(features, body, right, u, width, req.simplify_px)
        assumptions.append(
            f"Intersection of {len(masks)} silhouettes with through cuts. Unseen pockets and recesses remain unknown."
        )
    elif req.mode == "flat":
        if not req.thickness_mm:
            assumptions.append("Provisional 5 mm thickness")
        assumptions.append("Constant thickness and through openings")
        body = "outline"
        upright = mask[::-1, :]
        features[body] = feature(
            contour(ndimage.binary_fill_holes(upright)), s, thickness, 0, req.simplify_px
        )
        cuts = {}
        for i, hole in enumerate(enclosed(upright), 1):
            k = f"opening_{i}"
            features[k] = feature(contour(hole), s, round(thickness + 2, 3), -1, req.simplify_px)
            cut = f"subtract_{i}"
            features[cut] = {"op": "cut", "tool": k, "stock": body}
            body = cuts[k] = cut
        if cuts:
            rules = {
                "product": {
                    "outer": "outline",
                    "cuts": cuts,
                    "through": list(cuts),
                    "min_wall_mm": req.min_wall_mm,
                }
            }
    elif req.mode == "turned":
        view = "front"
        if enclosed(mask):
            raise ValueError("Closed side openings need a multi-feature proposal")
        if not np.all(mask.any(axis=1)):
            raise ValueError("Use an upright, connected turned profile")
        left = mask.argmax(axis=1)
        right = w - mask[:, ::-1].argmax(axis=1)
        radii = (right - left)[::-1] / 2
        profile = (
            [(0.0, 0.0)]
            + [(float(r), i + offset) for i, r in enumerate(radii) for offset in (0, 1)]
            + [(0.0, float(h))]
        )
        edge = LineString(profile[1:-1]).simplify(req.simplify_px)
        if len(edge.coords) > 254:
            raise ValueError("Reduce side detail for the turned profile")
        points = clean([(r * s, z * s) for r, z in [profile[0], *edge.coords, profile[-1]]])
        body = "turn"
        features[body] = {"op": "revolve", "origin": [0, 0, 0], "profile": points, "angle_deg": 360}
        assumptions.append("Upright axis of symmetry and solid interior")
    if req.proposal:
        src = req.proposal
        assumptions.append("Agent-supplied geometry. Hidden surfaces are not observed.")
    else:
        graph = {
            "version": "model.v1",
            "unit": "mm",
            "features": features,
            "parts": {"product": {"body": body, "density_kg_m3": req.density_kg_m3}},
            "occurrences": {"product": {"part": "product", "origin": [0, 0, 0]}},
        }
        src = Custom(kind="custom.v1", graph=graph, profile_rules=rules)
        assumptions.append(f"Density input {req.density_kg_m3:g} kg/m³")
    src, _ = prepare(src)
    info = {
        **meta,
        "view": view,
        "mode": req.mode,
        "reference": reference_id(req),
        "edge_budget_px": req.simplify_px + 2,
        "mm_per_pixel": s,
        "width_mm": width,
        "thickness_mm": thickness if req.mode == "flat" else None,
        "min_iou": req.min_iou,
        "assumptions": assumptions,
        "dimensions_supplied": bool(req.width_mm and (req.mode != "flat" or req.thickness_mm)),
        "features": {k: v["op"] for k, v in src.graph["features"].items()},
    }
    return src, info, [Image.fromarray(m.astype("uint8") * 255) for m in masks]
