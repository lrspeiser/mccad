"""Regenerate the offline quick-layout measurements and transparent plan views from pinned STEP."""

import json

from .session import root


def generate(name):
    import cadquery as cq
    import numpy as np

    from ..kitbot.views import renderer
    from .design import base, interface, orientation, parts, source, subset

    directory = root() / "catalog"
    directory.mkdir(exist_ok=True, parents=True)
    actor, snap = renderer(directory)
    model = source(name)
    rows = model["items"]
    indices = subset() if name == "kitbot" else list(range(len(rows)))
    info = {
        "sha256": model["sha256"],
        "items": [{k: rows[i][k] for k in ("id", "box")} for i in indices],
    }
    solids = parts(name)
    shape = cq.Compound.makeCompound([solids[i] for i in indices])
    v, f = shape.tessellate(0.5, 0.55)
    xyz = np.asarray([p.toTuple() for p in v])
    faces = np.asarray(f)
    if name == "kitbot":
        info["base"] = base()
        case = next(r["box"] for r in info["items"] if r["id"] == "1.231.28.20")
        xyz -= np.array([(case[0] + case[3]) / 2, (case[1] + case[4]) / 2, case[2]])
        shades = ["a16a32", "ffc665", "ffe6ad"]
    else:
        info["interface"] = interface(name)
        xyz = xyz @ orientation(name).T
        shades = ["456078", "3bbcae", "9deee0"]
    z = xyz[faces, 2].mean(1)
    lo, hi = np.quantile(z, [0.34, 0.83])
    items = [
        actor(xyz, faces[m], c)
        for m, c in zip([z < lo, (z >= lo) & (z < hi), z >= hi], shades, strict=True)
        if m.any()
    ]
    span = 2 * int(np.ceil(np.abs(xyz[:, :2]).max() + 3))
    info["span"] = span
    snap(name, items, (0, 0, 80), (0, -0.000001, 1), span, 760, 760)
    (directory / (name + ".json")).write_text(json.dumps(info, separators=(",", ":")))
    print(f"{name} · {len(indices)} occurrences")


def refresh():
    import os
    import subprocess
    import sys
    from concurrent.futures import ThreadPoolExecutor

    app = os.getenv("MCCAD_EXECUTABLE")
    cmd = [app, "--studio-render"] if app else [sys.executable, "-m", "mccad.studio.render"]

    def run(name):
        return subprocess.run(
            [*cmd, "--catalog", name], check=True, capture_output=True, text=True, timeout=1000
        ).stdout.strip()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, ["kitbot", "x2i", "rev", "x2"]))
    return {"status": "completed", "folder": str(root() / "catalog"), "results": results}
