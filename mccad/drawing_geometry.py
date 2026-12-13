"""Extract drawing vectors and measure reopened solid geometry in a kernel worker."""

import json
import math
import sys
from pathlib import Path

import cadquery as cq
import ezdxf
from OCP.BRepLib import BRepLib
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape

from .exchange import components, read
from .packages import save, sha
from .solids import extents, readback
from .study import digest

AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}
# Right-side view has +Y to the right so it lies to the right of the front view.
VIEWS = {
    "top": (AXES["z"], AXES["x"]),
    "front": ((0, -1, 0), AXES["x"]),
    "right": (AXES["x"], AXES["y"]),
    "isometric": ((1, -1, 1), (1, 1, 0)),
}
CURVE_DEFLECTION_MM = 0.015


def orthographic(shape, direction, right, *, hidden):
    projector = HLRAlgo_Projector(gp_Ax2(gp_Pnt(), gp_Dir(*direction), gp_Dir(*right)))
    hlr = HLRBRep_Algo()
    hlr.Add(shape.wrapped)
    hlr.Projector(projector)
    hlr.Update()
    hlr.Hide()
    result = HLRBRep_HLRToShape(hlr)

    def edges(getters):
        for get in getters:
            projected = get()
            if not projected.IsNull():
                if not BRepLib.BuildCurves3d_s(projected):
                    raise ValueError("A projected CAD edge could not be reconstructed")
                yield from cq.Shape.cast(projected).Edges()

    visible = list(edges((result.VCompound, result.Rg1LineVCompound, result.OutLineVCompound)))
    obscured = list(edges((result.HCompound, result.OutLineHCompound))) if hidden else []
    if not visible:
        raise ValueError("CAD projection returned no visible edges")
    return visible, obscured


def curves(edges):
    for edge in edges:
        if edge.geomType() == "LINE":
            points = (edge.startPoint(), edge.endPoint())
        else:
            points, _ = edge.sample(CURVE_DEFLECTION_MM)
            if points and edge.IsClosed():
                points.append(points[0])
        if len(points) >= 2:
            yield [[p.x, p.y] for p in points]


def view_edges(shape, name, hidden):
    shown, masked = orthographic(shape, *VIEWS[name], hidden=hidden and name != "isometric")
    bounds = extents(cq.Compound.makeCompound(shown))
    return {
        "bounds_mm": [bounds[0], bounds[1], bounds[3], bounds[4]],
        "visible": list(curves(shown)),
        "hidden": list(curves(masked)),
    }


def section_at(shape, spec, bounds):
    axis = spec["axis"]
    i = "xyz".index(axis)
    at = spec["at_mm"]
    if not bounds[i] + 1e-6 < at < bounds[i + 3] - 1e-6:
        raise ValueError(f"Section {axis.upper()}={at:g} must cross the solid interior")
    if any(
        face.geomType() == "PLANE"
        and abs(face.normalAt().toTuple()[i]) > 1 - 1e-9
        and abs(face.Center().toTuple()[i] - at) < 1e-6
        for face in shape.Faces()
    ):
        raise ValueError("Move the section off a coplanar face to identify a unique cut")
    origin = tuple(at if index == i else 0 for index in range(3))
    right = AXES["y"] if axis == "x" else AXES["x"]
    normal = (0, -1, 0) if axis == "y" else AXES[axis]
    plane = cq.Plane(origin, xDir=right, normal=normal)
    cut = cq.Workplane(plane).add(shape).section().val()
    planar = plane.toLocalCoords(cut)
    if not planar.Faces() or not planar.isValid():
        raise ValueError("Section does not cut a valid closed solid region")
    wires = planar.Wires()
    if any(not wire.IsClosed() for wire in wires):
        raise ValueError("Section returned an open boundary")
    return planar


def opening_circles(solid, top):
    """Report full circular internal wires on the highest XY face, with part coordinates."""
    openings = {}
    for face in solid.Faces():
        if (
            face.geomType() != "PLANE"
            or face.normalAt().z < 1 - 1e-9
            or abs(face.Center().z - top) > 1e-6
        ):
            continue
        for wire in face.innerWires():
            edges = wire.Edges()
            if not edges or any(edge.geomType() != "CIRCLE" for edge in edges):
                continue
            circle = edges[0]._geomAdaptor().Circle()
            center, radius = circle.Location().Coord(), circle.Radius()
            if abs(sum(edge.Length() for edge in edges) - math.tau * radius) > 1e-6:
                continue
            if not all(
                math.dist(center, edge._geomAdaptor().Circle().Location().Coord()) <= 1e-6
                and abs(radius - edge.radius()) <= 1e-6
                for edge in edges
            ):
                continue
            key = tuple(round(v, 9) for v in (*center, radius))
            openings[key] = {"center_mm": list(center), "diameter_mm": 2 * radius}
    if len(openings) > 128:
        raise ValueError("More than 128 circular openings on this top face. Select a smaller part.")
    return [{"id": f"C{i}", **row} for i, (_, row) in enumerate(sorted(openings.items()), start=1)]


def section_dxf(path, section):
    """Preserve analytic line and circular arc edges and compare them after DXF readback."""
    from cadquery.occ_impl.exporters.dxf import DxfDocument

    original = section.Edges()
    if any(e.geomType() not in {"LINE", "CIRCLE"} for e in original):
        raise ValueError("Section DXF currently requires line and circular edges")
    doc = DxfDocument()
    doc.document.units = ezdxf.units.MM
    doc.add_shape(section).document.saveas(path)
    reopened = ezdxf.readfile(path)
    entities = list(reopened.modelspace())
    if (
        reopened.units != ezdxf.units.MM
        or len(entities) != len(original)
        or any(e.dxftype() not in {"LINE", "CIRCLE", "ARC"} for e in entities)
    ):
        raise ValueError("Section DXF changed units, entity count or analytic curve types")
    wires = cq.importers.importDXF(str(path), tol=1e-7).wires().vals()
    if len(wires) != len(section.Wires()) or any(not w.IsClosed() for w in wires):
        raise ValueError("Section DXF did not reopen with its closed wires")

    def signature(edge):
        ends = sorted((edge.startPoint().toTuple(), edge.endPoint().toTuple()))
        sig = [edge.Length(), *extents(edge), *edge.positionAt(0.5).toTuple()]
        if edge.IsClosed():
            return [edge.Length(), *extents(edge), *edge.arcCenter().toTuple(), edge.radius()]
        return [*sig, *ends[0], *ends[1]]

    remaining = [signature(edge) for wire in wires for edge in wire.Edges()]
    for edge in original:
        expected = signature(edge)
        index = next(
            (
                i
                for i, actual in enumerate(remaining)
                if len(actual) == len(expected)
                and max(abs(a - b) for a, b in zip(expected, actual, strict=True)) < 1e-5
            ),
            None,
        )
        if index is None:
            raise ValueError("Section DXF moved or distorted an edge")
        remaining.pop(index)
    if remaining:
        raise ValueError("Section DXF introduced extra edges")
    return {
        "file": path.name,
        "unit": "mm",
        "loops": len(wires),
        "entities": len(entities),
        "sha256": sha(path),
        "role": "section_reference",
    }


def native_solids(root):
    from .solids import location

    plan = json.loads((root / "plan.json").read_text())
    graph = plan["model"]
    parts = {}
    for name in graph["parts"]:
        imported = cq.importers.importStep(str(root / f"part-{name}.step")).solids().vals()
        if len(imported) != 1 or not imported[0].isValid():
            raise ValueError(f"Native part {name} has no unique valid STEP solid")
        parts[name] = imported[0]
    expected = {
        name: parts[occ["part"]].moved(location(plan["placements"][name]))
        for name, occ in graph["occurrences"].items()
    }
    return parts, readback(root / "assembly.step", expected)


def exchange_solids(root):
    tree = json.loads((root / "edit-tree.json").read_text())
    known = {row["id"] for row in tree["instances"]}
    parts, placements = {}, {}
    for _, _, names, world, shape in components(read(root / "assembly.step")):
        key = names[-1].split(" ", 1)[0]
        if key not in known or key in parts:
            raise ValueError("Unexpected STEP occurrence after exchange verification")
        parts[key] = shape
        placements[key] = shape.moved(world)
    if set(parts) != known:
        raise ValueError("STEP occurrence count changed since exchange verification")
    return parts, placements


def analyze(spec, index, parts, placed):
    key = spec["part"]
    if key:
        shape = parts[key]
        solids = [shape]
    else:
        solids = list(placed.values())
        shape = cq.Compound.makeCompound(solids)
    if any(not solid.Solids() or not solid.isValid() for solid in solids):
        raise ValueError("Drawing selection must contain valid solid geometry")
    if len(shape.Edges()) > 15000:
        raise ValueError("Select a simpler drawing target with at most 15000 edges")
    bounds = extents(shape)
    if not all(math.isfinite(v) for v in bounds):
        raise ValueError("Drawing shape has non-finite bounds")
    nominal = {axis: bounds[i + 3] - bounds[i] for i, axis in enumerate(AXES)}
    checks = [
        check
        | {
            "actual_mm": nominal[check["axis"]],
            "passed": abs(nominal[check["axis"]] - check["nominal_mm"])
            <= check["tolerance_mm"] + 1e-8,
        }
        for check in spec["checks"]
    ]
    openings = opening_circles(shape, bounds[5]) if key else []
    section = section_at(shape, spec["section"], bounds) if spec["section"] else None
    info = {
        "sheet": index,
        "target": key or "assembly",
        "frame": "part" if key else "assembly",
        "bounds_mm": list(bounds),
        "spans_mm": nominal,
        "span_checks": checks,
        "openings": openings,
        "section": None
        if section is None
        else spec["section"] | {"closed_loops": len(section.Wires())},
    }
    if (
        section is not None
        and spec["section"]["dxf"]
        and any(edge.geomType() not in {"LINE", "CIRCLE"} for edge in section.Edges())
    ):
        raise ValueError("Section DXF currently requires line and circular edges")
    return info, shape, section


def draw(root):
    payload = json.loads((root / "drawing-request.json").read_text())
    pin, sheets = payload["pin"], payload["sheets"]
    parts, placed = (native_solids if pin["kind"] == "native" else exchange_solids)(root)
    analyzed = [analyze(spec, i, parts, placed) for i, spec in enumerate(sheets, 1)]
    measured = [info for info, _, _ in analyzed]
    plan_sha = digest(
        {"version": "drawing.v1", "source": pin, "sheets": sheets, "measurements": measured}
    )
    if payload["planned_sha256"] and payload["planned_sha256"] != plan_sha:
        raise ValueError("Drawing inputs changed since the checked plan")
    report = {
        "version": "drawing.v1",
        "source": pin,
        "plan_sha256": plan_sha,
        "unit": "mm",
        "sheets": measured,
        "span_checks_passed": all(
            row["passed"] for item in measured for row in item["span_checks"]
        ),
        "pages": sum(
            1
            + (spec["section"] is not None)
            + math.ceil(len(item["openings"]) / 24)
            + bool(spec["notes"] and not spec["section"] and not item["openings"])
            for spec, item in zip(sheets, measured, strict=True)
        ),
        "drawing_status": "review_only",
        "geometry_files": {"assembly.step": sha(root / "assembly.step")},
    }
    if pin["kind"] == "native":
        for info in measured:
            if info["frame"] == "part":
                name = f"part-{info['target']}.step"
                report["geometry_files"][name] = sha(root / name)
    if payload["render"]:
        from .drawing_pdf import SheetWriter

        pdf = SheetWriter(root / "drawing.pdf", pin, report["pages"])
        for spec, (info, shape, section) in zip(sheets, analyzed, strict=True):
            views = {name: view_edges(shape, name, spec["hidden_lines"]) for name in VIEWS}
            pdf.model(spec, info, views)
            info["views"] = {
                name: {edge: len(view[edge]) for edge in ("visible", "hidden")}
                for name, view in views.items()
            }
            if section is not None:
                if spec["section"]["dxf"]:
                    name = f"section-{info['sheet']}.dxf"
                    info["section"]["dxf_readback"] = section_dxf(root / name, section)
                pdf.section(spec, info, section, list(curves(section.Edges())))
            pdf.openings(spec, info)
        pdf.finish()
    save(root, "drawing-report.json", report)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    try:
        draw(root)
    except ValueError as error:
        save(root, "drawing-report.json", {"diagnostic": str(error)})
