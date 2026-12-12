"""Run inside a child process so native CAD logs cannot corrupt MCP stdio."""

import hashlib
import json
import math
import sys
from pathlib import Path

import cadquery as cq
import OCP

from .carrier import carrier_model
from .electronics import write_electronics
from .solids import evaluate
from .study import BOARD, STOCK, G, Part, Study


def build_solid(part, span):
    graph = carrier_model(part, span)
    # The trusted generator emits an ordered chain. Keep v1 usable without Rust.
    features = graph["features"]
    carrier = evaluate(features, features)[graph["parts"]["carrier"]["body"]]
    return cq.Workplane("XY").newObject([carrier])


def check_step(path, expected_mm3):
    bodies = cq.importers.importStep(str(path)).solids().vals()
    if len(bodies) != 1 or not bodies[0].isValid():
        raise ValueError("invalid carrier STEP")
    volume = bodies[0].Volume()
    if not math.isclose(volume, expected_mm3, rel_tol=1e-7):
        raise ValueError("STEP volume differs from analytic section")
    return volume


def produce(root: Path):
    s = Study.model_validate_json((root / "study.json").read_text())
    row = json.loads((root / "candidate.json").read_text())
    p = Part(**row["part"])
    length = s.span_mm
    beam = build_solid(p, length)
    step = root / "carrier.step"
    for name in ("carrier.step", "carrier.stl", "carrier.brep"):
        cq.exporters.export(beam, str(root / name))
    area, z0, i = p.section()
    volume = check_step(step, area * length)
    # A cross-section for extrusion, in local y,z. No sheet-metal unfolding implied.
    section = beam.faces("<X").val()
    plane = cq.Plane(origin=(0, 0, 0), xDir=(0, 1, 0), normal=(1, 0, 0))
    outline = cq.Workplane(plane).newObject(section.Wires())
    cq.exporters.exportDXF(outline, str(root / "profile.dxf"))
    b = BOARD
    envelope = cq.Workplane("XY").box(b["length_mm"], b["width_mm"], b["height_mm"])
    envelope = envelope.translate((length - b["length_mm"] / 2, 0, b["height_mm"] / 2))
    assy = cq.Assembly(name="instrument")
    assy.add(beam, name="carrier")
    assy.add(envelope, name="board_substrate")
    assy.export(str(root / "assembly.step"))
    shapes = cq.importers.importStep(str(root / "assembly.step")).solids().vals()
    if len(shapes) != 2 or not all(sh.isValid() for sh in shapes):
        raise ValueError("expected carrier and board after assembly import")
    write_electronics(root, p)
    (root / "case.json").write_text(
        json.dumps(
            {
                "schema_version": "cantilever.v1",
                "step_sha256": hashlib.sha256(step.read_bytes()).hexdigest(),
                "span_mm": length,
                "volume_mm3": volume,
                "material": STOCK[p.material],
                "end_load_n": s.end_force_n + s.upset_g * G * b["populated_mass_g"] / 1000,
                "acceleration_m_s2": s.upset_g * G,
                "support": "clamp x=0",
                "load": "traction x=span and body force, both toward -Z",
            },
            indent=2,
        )
        + "\n"
    )
    (root / "geometry.json").write_text(
        json.dumps(
            {
                "cadquery": cq.__version__,
                "ocp": OCP.__version__,
                "step_volume_mm3": volume,
                "area_mm2": area,
                "neutral_axis_z_mm": z0,
                "iy_mm4": i,
                "assembly_solids": len(shapes),
                "pcb_to_assembly": "x=span_mm-24+pcb_x, y=8-pcb_y, top copper at z=1.6 mm",
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    produce(Path(sys.argv[1]))
