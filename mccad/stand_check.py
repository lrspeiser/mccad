"""Reopen the actual riser and check the dado fit, screen clearance and deck bending."""

import json
import sys
from math import isclose
from pathlib import Path

import cadquery as cq
import ezdxf
import numpy as np

from .packages import save, sha
from .sequence import assemble
from .solids import extents, location, readback
from .stand import ALLOW, SEAT, Riser
from .strength import report
from .study import G


def beam(span, depth, thickness, modulus, density, payload_kg):
    """Independent 20-element Euler-Bernoulli stiffness solve. Simply supported, N/mm."""
    n = 20
    length = span / n
    inertia = depth * (thickness - SEAT) ** 3 / 12
    stiffness = modulus * inertia / length**3
    a, b = 6 * length, 2 * length**2
    element = stiffness * np.array(
        [[12, a, -12, a], [a, 2 * b, -a, b], [-12, -a, 12, -a], [a, b, -a, 2 * b]]
    )
    q = depth * thickness * density * 1e-9 * G
    weight = q * length * np.array([0.5, length / 12, 0.5, -length / 12])
    K = np.zeros((2 * (n + 1), 2 * (n + 1)))
    f = np.zeros(2 * (n + 1))
    f[n] = payload_kg * G
    for i in range(n):
        section = slice(2 * i, 2 * i + 4)
        K[section, section] += element
        f[section] += weight
    free = np.delete(np.arange(len(f)), [0, 2 * n])
    u = np.zeros_like(f)
    u[free] = np.linalg.solve(K[np.ix_(free, free)], f[free])
    return {
        "sag_mm": float(u[n]),
        "nodes_mm": u[::2].tolist(),
        "reaction_n": (f - K @ u)[[0, 2 * n]].tolist(),
    }


def verify(root):
    case = json.loads((root / "load.json").read_text())
    plan = json.loads((root / "plan.json").read_text())
    task = Riser.model_validate(case["requirement"])
    parts = {
        key: cq.importers.importStep(str(root / f"part-{key}.step")).solids().val()
        for key in ("end", "deck")
    }
    placed = {
        k: parts[o["part"]].moved(location(plan["placements"][k]))
        for k, o in plan["model"]["occurrences"].items()
    }
    step = root / "assembly.step"
    shapes = readback(step, placed)
    top = shapes["deck"]
    x, y, z, r, s, h = extents(top)
    w, d, g = r - x, s - y, h - z
    supports = []
    seats = 0
    for name in ("left", "right"):
        lo, front, bottom, hi, back, seat = extents(shapes[name])
        supports.append((lo + hi) / 2)
        if not (
            abs(front - y) < 1e-6
            and abs(back - s) < 1e-6
            and abs(bottom) < 1e-6
            and abs(seat - z - SEAT) < 1e-6
            and abs(hi - lo - g) < 1e-6
        ):
            raise ValueError("side panel placement mismatch")
        # The nominal slot must be empty right up to its roof. Check the roof and both shoulders too.
        pocket = cq.Solid.makeBox(hi - lo + 2 * ALLOW, d, SEAT, (lo - ALLOW, y, z))
        if top.intersect(pocket).Volume() > 1e-6:
            raise ValueError("undersize dado")
        for a, width, b, height in [
            (lo - ALLOW, hi - lo + 2 * ALLOW, seat, 1),
            (lo - ALLOW - 1, 1, z, SEAT),
            (hi + ALLOW, 1, z, SEAT),
        ]:
            probe = cq.Solid.makeBox(width, d, height, (a, y, b))
            if not isclose(top.intersect(probe).Volume(), probe.Volume(), abs_tol=1e-6):
                raise ValueError("missing dado bearing surface")
        if shapes[name].distance(top) < 1e-6:
            seats += 1
    result = beam(
        supports[1] - supports[0],
        d,
        g,
        case["longitudinal_mpa"],
        case["density_kg_m3"],
        task.display_mass_kg,
    )
    if not isclose(
        sum(s.Volume() for s in shapes.values()) * case["density_kg_m3"] * 1e-6,
        json.loads((root / "properties.json").read_text())["mass_g"],
        abs_tol=1e-5,
    ):
        raise ValueError("stand material or mass mismatch")
    dim = {
        "mass_g": sum(s.Volume() for s in shapes.values()) * case["density_kg_m3"] * 1e-6,
        "d": d,
        "g": g,
        "net": g - SEAT,
        "span": supports[1] - supports[0],
        "h": h,
        "modulus": case["longitudinal_mpa"],
        "density": case["density_kg_m3"],
    }
    stress = report(
        task,
        case["design"]["wood"],
        dim,
        lambda payload: beam(dim["span"], d, g, dim["modulus"], dim["density"], payload),
    )
    save(root, "stress.json", stress | {"assembly_step_sha256": sha(step)})
    gap = h + task.housing_bottom_mm - task.laptop_top_mm
    result.update(
        assembly_step_sha256=sha(step),
        size_mm=[w, d, h],
        edge_margins_mm=[(w - task.display_width_mm) / 2, (d - task.display_depth_mm) / 2],
        seats=seats,
        nominal_gap_mm=gap,
        loaded_gap_mm=gap - task.allowance_mm - result["sag_mm"],
        scope="Upright housing edge vs laptop top. 20 beam elements, centered static load plus self weight, both supports ideal.",
    )
    end = cq.Workplane("XY").newObject(parts["end"].Faces()).faces(">Z")
    cq.exporters.exportDXF(cq.Workplane("XY").newObject(end.wires().vals()), str(root / "end.dxf"))
    doc = ezdxf.new("R2010", units=ezdxf.units.MM)
    doc.layers.add("OUTLINE", color=7)
    doc.layers.add("UNDERSIDE_4MM_DEEP", color=3)

    def rectangle(a, b, layer):
        doc.modelspace().add_lwpolyline(
            [(a, 0), (b, 0), (b, d), (a, d)], close=True, dxfattribs={"layer": layer}
        )

    rectangle(0, w, "OUTLINE")
    for center in supports:
        rectangle(center - x - g / 2 - ALLOW, center - x + g / 2 + ALLOW, "UNDERSIDE_4MM_DEEP")
    doc.saveas(root / "deck.dxf")
    save(root, "fit.json", result)
    save(
        root,
        "sequence.json",
        assemble(
            plan,
            [
                ("Left support", 0.2, 1.25, [([["left"]], (-430, 0, 0), 0, 0)]),
                ("Right support", 1.25, 2.3, [([["right"]], (430, 0, 0), 0, 0)]),
                ("Seat the deck", 2.35, 4, [([["deck"]], (0, 0, 450), 0, 0)]),
            ],
            5,
        ),
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
