"""Contact geometry from installed STEP. All solver geometry is in the declared local SI frame."""

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .contact_model import defaults
from .revisions import model_binary
from .roller_measure import geometry
from .roller_trials import bank_data, frame


def wheel(body, spec, axes, origin):
    # Determine the axis from recurring coaxial surfaces of the selected hub diameter.
    candidates = []
    for f in body.Faces():
        if f.geomType() != "CYLINDER":
            continue
        cyl = f._geomAdaptor().Cylinder()
        if abs(cyl.Radius() * 2 - spec.hub_mm) > 0.05:
            continue
        a = np.asarray(cyl.Axis().Direction().Coord())
        p = np.asarray(cyl.Axis().Location().Coord())
        a *= np.sign(a[np.argmax(abs(a))])
        candidates.append((a, p - a * (a @ p)))
    if not candidates or not np.allclose(candidates, candidates[0], atol=1e-4, rtol=0):
        raise ValueError(f"Select an unambiguous coaxial hub diameter on {spec.instance}")
    a, p = candidates[0]
    vs, _ = body.tessellate(0.035, 0.10)
    points = np.array([v.toTuple() for v in vs]) - p
    z = points @ a
    radius = float(np.linalg.norm(points - np.outer(z, a), axis=1).max())
    center = p + 0.5 * (z.min() + z.max()) * a
    length = float(np.ptp(z))
    meta = {
        "instance": spec.instance,
        "axis": a.tolist(),
        "center_mm": center.tolist(),
        "span_mm": length,
        "diameter_mm": 2 * radius,
        "solid_valid": body.isValid(),
        "samples": len(points),
    }
    return meta, {
        "axis": (axes @ a).tolist(),
        "center": (axes @ (center - origin) * 0.001).tolist(),
        "radius": 0.001 * radius,
        "half": 0.0005 * length,
        "ratio": spec.ratio,
        "free_axis": spec.free_axis,
    }


def assembly(cfg, bank, material):
    axes = frame(cfg)
    origin = np.asarray(cfg.origin_mm)
    _, ids, load = geometry(bank["source"])
    for r in bank["rollers"]:
        if r["instance"] not in ids or r["placement"] != ids[r["instance"]]["matrix"]:
            raise ValueError("Survey no longer matches installation")
    if {r["instance"] for r in bank["rollers"]}.intersection(
        [w.instance for w in cfg.wheels] + cfg.boundaries
    ):
        raise ValueError("Duplicate contact bodies")
    drums = bank_data(cfg, bank, axes)
    wheel_data = []
    for spec in cfg.wheels:
        detail, drum = wheel(load(spec.instance), spec, axes, origin)
        wheel_data.append(detail)
        drums.append(drum)
    if len(drums) > 48:
        raise ValueError("Limit total contacts to 48 wheels and rollers")
    surfaces = []
    metadata = []
    count = 0
    for k in cfg.boundaries:
        body = load(k)
        if not body.isValid() or len(body.Solids()) != 1:
            raise ValueError(f"Invalid boundary {k}")
        vs, fs = body.tessellate(0.2, 0.38)
        count += len(fs)
        if count > 180000 or not fs:
            raise ValueError("Choose fewer or simpler stationary boundaries")
        vertices = (np.array([v.toTuple() for v in vs]) - origin) @ axes.T * 0.001
        surfaces.append(np.round(vertices[fs], 8).tolist())
        metadata.append({"instance": k, "name": ids[k]["names"][-1], "triangles": len(fs)})
    base = defaults(bank["diameter_mm"] * 0.001, material)
    gate = cfg.gate_mm
    limits = {
        "drums": drums,
        "lower": np.multiply(cfg.region_mm[0], 0.001).tolist(),
        "upper": np.multiply(cfg.region_mm[1], 0.001).tolist(),
        "queue": np.multiply(cfg.queue_mm, 0.001).tolist(),
        "gate_z": [gate[3] * 0.001, gate[4] * 0.001],
    }
    base.update(
        bank=limits,
        drop=0.0,
        initial=0.0,
        roller_mass=cfg.roller_mass_kg,
        torque=cfg.torque_nm,
        dt=cfg.step_ms * 0.001,
        duration=cfg.duration_s,
        outlet=gate[0] * 0.001,
        finish=gate[1] * 0.001,
        half_width=gate[2] * 0.001,
    )
    return {
        "base": base,
        "source": bank["source"],
        "rollers": [r["instance"] for r in bank["rollers"]],
        "wheels": wheel_data,
        "boundaries": metadata,
        "surfaces": surfaces,
    }


class Solver:
    def __init__(self, surfaces):
        self.prefix = (
            b'{"surfaces":'
            + json.dumps(surfaces, allow_nan=False, separators=(",", ":")).encode()
            + b',"cases":'
        )

    def solve(self, cases):
        data = (
            self.prefix + json.dumps(cases, allow_nan=False, separators=(",", ":")).encode() + b"}"
        )
        if len(data) > 31999999:
            raise ValueError("Scene exceeds solver capacity")
        r = subprocess.run(
            [str(model_binary()), "--contact-scene"],
            input=data,
            env={},
            capture_output=True,
            check=False,
            timeout=240,
        )
        if r.returncode:
            raise ValueError("Scene solve failed. " + r.stderr.decode(errors="replace")[:180])
        rows = json.loads(r.stdout)
        if len(rows) != len(cases):
            raise ValueError("Missing solver output")
        return rows

    def batch(self, cases):
        n = min(96, max(8, (len(cases) + 3) // 4))
        with ThreadPoolExecutor(max_workers=4) as pool:
            return [
                r
                for result in pool.map(
                    self.solve, [cases[i : i + n] for i in range(0, len(cases), n)]
                )
                for r in result
            ]
