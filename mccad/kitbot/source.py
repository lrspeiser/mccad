"""Import the official, immutable FIRST KitBot assembly, with its XDE occurrence IDs."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..exchange import components, read, transform
from ..solids import extents

URL = "https://firstfrc.blob.core.windows.net/frc2026/KitBot/KB-2026-rev.step"
SHA = "6b76f73e67ab6cad04a6dc03cb50dedee547fe2153f983d2e0fdd1858d1fc515"


def verify(path):
    with Path(path).open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != SHA:
            raise ValueError(
                "Expected FIRST KB-2026-rev.step. The file differs from the benchmark revision."
            )


def acquire(cache, supplied=None):
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / "KB-2026-rev.step"
    if supplied:
        verify(supplied)
        return Path(supplied)
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=cache, suffix=".step") as f:
            subprocess.run(
                [
                    "curl",
                    "-q",
                    "-fsSL",
                    "--proto",
                    "=https",
                    "--max-filesize",
                    "55000000",
                    "--max-time",
                    "180",
                    "-o",
                    f.name,
                    URL,
                ],
                check=True,
            )
            verify(f.name)
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as out:
                shutil.copyfileobj(f, out)
            os.replace(out.name, path)
    verify(path)
    return path


def load(path):
    verify(path)
    doc = read(path)
    for key, ref, names, loc, shape in components(doc):
        world = shape.located(loc)
        yield (
            {
                "id": key,
                "ref": ref,
                "name": names[-1],
                "parents": names[:-1],
                "matrix": transform(loc),
                "box": [round(x, 5) for x in extents(world)],
            },
            world,
        )


def inventory(path, out):
    rows = [r for r, _ in load(path)]
    out.write_text(json.dumps(rows, indent=2))
    return len(rows)


BEAR = "6d91fdee88b026043e1384b2092979c6cc22111483fbfc5b9e651119adeeb3d8"


def donor():
    from ..robot_fleet import Entrant, align

    return align(
        Entrant(
            id="bearracuda",
            source=BEAR,
            ground_center_mm=[-32.36, 4.2, 76.77],
            forward="+y",
            up="-z",
            modules=["1.3", "1.6"],
            pickup="1.3.21:0",
            retained_kg=50,
            module_kg=5,
            wheelbase_mm=527,
            track_mm=527,
            release_x_m=1.15,
            release_z_m=0.68,
        )
    )["donor"]


def measure(path, out):
    """Regenerate the clearance table using unmodified STEP solids, in millimetres."""
    import cadquery as cq
    import numpy as np

    from ..assembly_edit import home
    from ..exchange import placement
    from ..robot_fleet import conflict_intervals

    rows = list(load(path))
    parts = {p["id"]: s for p, s in rows}
    bounds = {p["id"]: p["box"] for p, s in rows}
    low, high = (
        np.array([bounds["1.200"], bounds["1.231.28.20"]]).reshape(-1, 3).min(0),
        np.array([bounds["1.200"], bounds["1.231.28.20"]]).reshape(-1, 3).max(0),
    )
    clear = {}
    for step in range(-4, 5):
        dy = step / 2
        box = cq.Solid.makeBox(
            float(high[0] - low[0]),
            float(high[1] - low[1]),
            float(high[2] + 220),
            (float(low[0]), float(low[1] + dy), -220),
        )
        distances = {}
        for k, s in parts.items():
            if k in ("1.200", "1.231.28.20"):
                continue
            x, y, z, X, Y, Z = bounds[k]
            if X < 5 or x > 198 or Y < -107 or y > -13 or z > 179 or Z < -226:
                continue
            d = s.distance(box)
            if d < 5:
                distances[k] = round(d, 3)
        clear[str(step)] = distances
    intake = donor()
    # Wheel-centred frame, forward = -Y, left = X, up = Z.
    mid = bounds["1.231.20.2.1"]
    cy = (mid[1] + mid[4]) / 2
    host = {}
    for k, (x, y, z, X, Y, Z) in bounds.items():
        if k.startswith("1.231.") or k in ("1.15", "1.26"):
            host[k] = [cy - Y, x, z - mid[2], cy - y, X, Z - mid[2]]
    conflicts = {}
    for dz in range(0, 106, 5):
        lo, hi, _i, _j = conflict_intervals(
            np.array(list(host.values())), np.array([p["bounds"] for p in intake]), dz, 3
        )
        conflicts[str(dz)] = [int(((lo <= dx) & (hi >= dx)).sum()) for dx in range(0, 261, 10)]
    holes = {}
    for p in intake:
        if p["id"] in ["1.6.97:0", "1.6.98:0"]:
            s = cq.Shape.importBin(
                str(home(BEAR) / "library" / (p["ref"].split(":")[1] + ".bin"))
            ).located(placement(p["matrix"]))
            holes[p["id"]] = sorted(
                [
                    [round(c, 2) for c in (*e.Center().toTuple(), 2 * e.radius())]
                    for e in s.Edges()
                    if e.geomType() == "CIRCLE" and e.IsClosed() and e.Center().z < 101
                ]
            )
    info = {
        "kit": SHA,
        "donor": BEAR,
        "counts": [len(rows), len(host), len(intake)],
        "box": [*low, *high],
        "clearance": clear,
        "conflicts": conflicts,
        "holes": holes,
        "references": {
            p["id"]: [p["name"], p["box"]]
            for p, s in rows
            if p["id"]
            in (
                "1.15",
                "1.200",
                "1.231.28.20",
                "1.231.28.19",
                "1.231.28.26",
                "1.231.29.3.1.1",
                "1.231.29.3.1.2",
                "1.231.29.3.1.3",
                "1.231.20.2.1",
            )
        },
        "transferred": {
            p["id"]: p["bounds"]
            for p in intake
            if p["id"] in ("1.3.21:0", "1.3.1:0", "1.3.124:0", "1.6.97:0")
        },
    }
    out.write_text(json.dumps(info, indent=2) + "\n")
