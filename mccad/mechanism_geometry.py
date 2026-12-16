"""Measure analytic bodies without product names, colors, hierarchy, or assembly order."""

import hashlib
import json
import math
from collections import Counter, defaultdict

import numpy as np

from .assembly_edit import installed, shape_library
from .imports import home
from .packages import sha


def signed_axis(a):
    axis = np.array(a, dtype=float)
    return axis * np.sign(axis[np.argmax(abs(axis))])


def body_features(solid):
    """Return complete outer cylindrical bands, bores and full analytic spheres in local mm.

    A valid solid cannot have overlapping faces on the same surface. Sum contiguous
    seam patches only at the same axis, center, diameter, span and normal direction.
    UV rectangle area rejects partial ends, cross-drilled and trimmed cylinders.
    """
    from OCP.TopAbs import TopAbs_FORWARD

    bands = defaultdict(list)
    faces = solid.Faces()
    spheres = []
    for face in faces:
        kind = face.geomType()
        if kind == "SPHERE":
            ball = face._geomAdaptor().Sphere()
            spheres.append((*ball.Location().Coord(), ball.Radius()))
        if kind != "CYLINDER":
            continue
        u, v, start, end = face.uvBounds()
        cylinder = face._geomAdaptor().Cylinder()
        radius = cylinder.Radius()
        length = end - start
        if length < 1e-5 or v <= u or radius < 1e-5:
            continue
        if not math.isclose(face.Area(), radius * (v - u) * length, rel_tol=1e-5):
            continue
        axis = np.array(cylinder.Axis().Direction().Coord())
        center = np.array(cylinder.Location().Coord()) + axis * (start + end) / 2
        outside = (face.wrapped.Orientation() == TopAbs_FORWARD) == cylinder.Direct()
        key = tuple(np.round([*center, *signed_axis(axis), 2 * radius, length], 7)) + (outside,)
        bands[key].append(v - u)
    surfaces = []
    for key, angles in bands.items():
        if abs(sum(angles) - math.tau) < 1e-5:
            surfaces.append(
                {
                    "center": list(key[:3]),
                    "axis": list(key[3:6]),
                    "diameter_mm": key[6],
                    "length_mm": key[7],
                    "external": key[8],
                    "patches": len(angles),
                }
            )
    sphere = None
    if (
        spheres
        and len(faces) == len(spheres)
        and np.allclose(spheres, spheres[0], atol=1e-6, rtol=0)
    ):
        x, y, z, r = spheres[0]
        if math.isclose(solid.Volume(), 4 * math.pi * r**3 / 3, rel_tol=1e-6):
            sphere = {"center": [x, y, z], "diameter_mm": 2 * r}
    return surfaces, sphere


def geometry(source):
    # Pass a positive field allowlist across the importer/recognizer boundary.
    doc = installed(source)
    definitions = doc["definitions"]
    rows = [(p["id"], p["ref"], p["matrix"]) for p in doc["instances"]]
    if len(rows) > 50000 or len(definitions) > 10000:
        raise ValueError("Split assemblies over 50000 occurrences or 10000 body definitions")
    _, cache, load = shape_library(definitions)
    lib = home(source) / "library"
    measured = {}
    hashes = {}
    excluded = {}
    for ref, meta in sorted(definitions.items()):
        hashes[ref] = sha(lib / (meta["library_ref"] + ".bin"))
        if not meta["valid"]:
            excluded[ref] = "invalid"
            continue
        if meta["kind"] != "Solid":
            excluded[ref] = "not_solid"
            continue
        measured[ref] = body_features(load(ref))
        cache.clear()
    placed = []
    balls = []
    skipped = Counter()
    keys = []
    for key, ref, matrix in sorted(rows):
        keys.append([key, hashes[ref], matrix])
        if ref in excluded:
            skipped[excluded[ref]] += 1
            continue
        origin = np.asarray(matrix)[:3, 3]
        transform = np.asarray(matrix)[:3, :3]
        surfaces, sphere = measured[ref]
        for band in surfaces:
            center = transform @ band["center"] + origin
            axis = signed_axis(transform @ band["axis"])
            placed.append(
                {
                    **band,
                    "instance": key,
                    "center": center.round(7).tolist(),
                    "axis": axis.round(9).tolist(),
                }
            )
        if sphere:
            balls.append(
                {
                    **sphere,
                    "instance": key,
                    "center": (transform @ sphere["center"] + origin).round(7).tolist(),
                }
            )
        if len(placed) > 150000:
            raise ValueError("Split assemblies with more than 150000 complete cylindrical surfaces")
    fingerprint = hashlib.sha256(json.dumps(keys, separators=(",", ":")).encode()).hexdigest()
    info = {
        "occurrences": len(rows),
        "definitions": len(definitions),
        "excluded": dict(skipped),
        "geometry_sha256": fingerprint,
        "external_bands": sum(x["external"] for x in placed),
        "bores": sum(not x["external"] for x in placed),
        "sphere_occurrences": len(balls),
    }
    return info, placed, balls
