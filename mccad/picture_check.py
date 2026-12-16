"""Project the actual STEP at the reference scale. No independent axis stretching."""

import json
import sys
from pathlib import Path

import cadquery as cq
import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from .packages import save, sha
from .solids import extents


def openings(mask):
    labels, _n = ndimage.label(ndimage.binary_fill_holes(mask) & ~mask)
    ids = np.flatnonzero(np.bincount(labels.ravel())[1:] >= 12) + 1
    return labels, ids


def project(root, shape, info, prefix):
    ref = np.asarray(Image.open(root / f"{prefix}-mask.png")) > 0
    h, w = ref.shape
    x, y = {"top": (0, 1), "front": (0, 2), "right": (1, 2)}[info["view"]]
    bounds = extents(shape)
    scale = info["mm_per_pixel"]
    size = [bounds[i + 3] - bounds[i] for i in (x, y)]
    verts, tri = shape.tessellate(max(0.003, min(0.1, scale / 3)), 0.1)
    if not tri or len(tri) > 800000:
        raise ValueError("Choose a simpler model for the picture comparison")
    pixels = [
        (
            round((v.toTuple()[x] - bounds[x]) / scale - 0.5),
            round(h - 0.5 - (v.toTuple()[y] - bounds[y]) / scale),
        )
        for v in verts
    ]
    # Reject a grossly wrong size before rendering, and keep out-of-frame geometry in the union.
    ow, oh = (int(np.ceil(v / scale)) for v in size)
    if max(ow, oh) > 4096:
        raise ValueError("Model size is incompatible with the image calibration")
    img = Image.new("L", (max(w, ow) + 2, max(h, oh) + 2))
    draw = ImageDraw.Draw(img)
    y0 = max(oh - h, 0) + 1
    for face in tri:
        draw.polygon([(pixels[k][0] + 1, pixels[k][1] + y0) for k in face], fill=255)
    truth = np.zeros((img.height, img.width), dtype=bool)
    truth[y0 : y0 + h, 1 : 1 + w] = ref
    pred = np.asarray(img) > 0
    iou = float((truth & pred).sum() / (truth | pred).sum())
    targets, expected = openings(truth)
    detected, actual = openings(pred)
    areas = np.bincount(targets.ravel())
    clear = np.bincount(targets[~pred], minlength=len(areas))
    matches = (clear[expected] / areas[expected]).tolist()
    # Enforce bidirectional, one-to-one matching. A large slot encompassing
    # the requested bore or an open notch must not pass as a round hole.
    matched = []
    for i in expected:
        hits = np.bincount(detected[targets == i])
        if len(hits) < 2:
            continue
        j = int(hits[1:].argmax() + 1)
        if hits[j] >= 0.7 * max(areas[i], np.count_nonzero(detected == j)):
            matched.append(j)
    # Global area can hide a small missing corner. Bound the worst distance
    # from any foreground cell to foreground in the other projection as well.
    if max(truth.shape) > 1500:
        raise ValueError("Projection is too large for this calibrated reference")
    max_error = float(
        max(
            ndimage.distance_transform_edt(~truth)[pred].max(initial=0),
            ndimage.distance_transform_edt(~pred)[truth].max(initial=0),
        )
    )
    checks = {
        "local_outline": max_error <= info["edge_budget_px"],
        "projected_size": all(
            abs(a - b * scale) <= max(1.75 * scale, 0.002)
            for a, b in zip(size, [w, h], strict=True)
        ),
        "silhouette": iou >= info["min_iou"],
        "openings": len(expected) == len(actual) and set(matched) == set(actual),
        "framing": not info["border_contact"] and not info["additional_regions"],
    }
    overlay = np.full((*truth.shape, 3), [235, 241, 245], dtype=np.uint8)
    overlay[truth & pred] = [35, 139, 136]
    overlay[truth & ~pred] = [222, 74, 44]
    overlay[pred & ~truth] = [72, 82, 199]
    Image.fromarray(overlay).save(root / f"{prefix}-match.png")
    return {
        **info,
        "max_material_error_px": max_error,
        "max_material_error_mm": max_error * scale,
        "projected_mm": size,
        "iou": iou,
        "expected_openings": len(expected),
        "seen_openings": len(actual),
        "opening_clear_fraction": matches,
        "matched_openings": len(set(matched)),
        "checks": checks,
    }


def compare(root):
    info = json.loads((root / "image-trace.json").read_bytes())
    step = root / "assembly.step"
    bodies = cq.importers.importStep(str(step)).solids().vals()
    if not bodies or not all(b.isValid() for b in bodies):
        raise ValueError("Cannot compare an invalid STEP")
    shape = cq.Compound.makeCompound(bodies)
    result = project(root, shape, info, "image")
    for which in ("front", "right"):
        if not (second := info.get(which)):
            continue
        result[which] = project(
            root,
            shape,
            second | {"min_iou": info["min_iou"], "edge_budget_px": info["edge_budget_px"]},
            which,
        )
        result["checks"].update({which + "_" + k: v for k, v in result[which]["checks"].items()})
    result.update(
        step_sha256=sha(step),
        status="failed"
        if not all(result["checks"].values())
        else "passed"
        if info["dimensions_supplied"]
        else "unverified",
        scope="Green is shared, orange is missing and blue is extra material. Camera perspective, hidden geometry, material and load rating remain unverified.",
    )
    save(root, "image-check.json", result)
    return result


if __name__ == "__main__":
    compare(Path(sys.argv[1]))
