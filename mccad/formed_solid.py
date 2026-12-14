"""Exact OCCT construction for revolved, swept, lofted, drafted and bent parts."""

import math

import cadquery as cq
import ezdxf
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
from OCP.Standard import Standard_Failure
from OCP.StdFail import StdFail_NotDone

from .packages import sha
from .sheet_fold import flat_pattern as folded_flat
from .sheet_fold import folded

FORMED = {"revolve", "sweep", "loft", "draft_extrude", "sheet_bend", "sheet_fold"}
SHEET = {"sheet_bend", "sheet_fold"}


def revolve(spec):
    x, y, z = spec["origin"]
    wire = cq.Wire.makePolygon(
        ((x + radius, y, z + height) for radius, height in spec["profile"]), close=True
    )
    return cq.Solid.revolve(wire, [], spec["angle_deg"], (x, y, z), (x, y, z + 1))


def sweep(spec):
    cursor = cq.Vector(*spec["start"])
    edges = []
    radius = spec["radius"]
    for i, segment in enumerate(spec["path"], start=1):
        end = cq.Vector(*segment["end"])
        if segment["kind"] == "line":
            edge = cq.Edge.makeLine(cursor, end)
        else:
            edge = cq.Edge.makeThreePointArc(cursor, cq.Vector(*segment["via"]), end)
            if edge.radius() <= radius + 1e-6:
                raise ValueError(
                    f"SWEEP_BEND_RADIUS: segment {i} needs room for the section radius"
                )
        if edges and edges[-1].tangentAt(1).dot(edge.tangentAt(0)) < 1 - 1e-10:
            raise ValueError(f"SWEEP_TANGENCY: segments {i - 1} and {i} must join tangentially")
        edges.append(edge)
        cursor = end
    path = cq.Wire.assembleEdges(edges)
    start = cq.Vector(*spec["start"])
    normal = edges[0].tangentAt(0)
    outer = cq.Wire.makeCircle(radius, start, normal)
    inner_radius = spec.get("inner_radius")
    inner = [cq.Wire.makeCircle(inner_radius, start, normal)] if inner_radius else []
    result = cq.Solid.sweep(outer, inner, path, makeSolid=True)
    expected = math.pi * (radius**2 - (inner_radius or 0) ** 2) * path.Length()
    if not math.isclose(result.Volume(), expected, rel_tol=1e-5, abs_tol=1e-7):
        raise ValueError(
            "SWEEP_VOLUME: swept geometry does not match the section area and path length"
        )
    return result


def loft(spec):
    builder = BRepOffsetAPI_ThruSections(True, spec["ruled"])
    builder.CheckCompatibility(False)
    builder.SetMutableInput(False)
    for section in spec["sections"]:
        z = section["z"]
        if section["kind"] == "circle":
            wire = cq.Wire.makeCircle(section["radius"], (*section["center"], z), (0, 0, 1))
        else:
            wire = cq.Wire.makePolygon(((x, y, z) for x, y in section["profile"]), close=True)
        builder.AddWire(wire.wrapped)
    builder.Build()
    if not builder.IsDone():
        raise ValueError("LOFT_FAILED: check section shape and vertex correspondence")
    return cq.Shape.cast(builder.Shape())


def draft_extrude(spec):
    wire = cq.Wire.makePolygon(((x, y, spec["z"]) for x, y in spec["profile"]), close=True)
    return cq.Solid.extrudeLinear(wire, [], (0, 0, spec["height"]), taper=spec["taper_deg"])


def sheet_bend(spec):
    width, thickness, inside = (spec[key] for key in ("width", "thickness", "inside_radius"))
    outside = inside + thickness
    first, second = spec["first_flange"], spec["second_flange"]
    angle = math.radians(spec["angle_deg"])

    def at(radius, turn):
        return cq.Vector(radius * math.sin(turn), 0, outside - radius * math.cos(turn))

    direction = cq.Vector(math.cos(angle), 0, math.sin(angle)) * second
    a, b = cq.Vector(-first, 0, thickness), cq.Vector(-first, 0, 0)
    inside_start, inside_end = at(inside, 0), at(inside, angle)
    outside_start, outside_end = at(outside, 0), at(outside, angle)
    near, far = inside_end + direction, outside_end + direction
    line, arc = cq.Edge.makeLine, cq.Edge.makeThreePointArc
    edges = [
        line(a, inside_start),
        arc(inside_start, at(inside, angle / 2), inside_end),
        line(inside_end, near),
        line(near, far),
        line(far, outside_end),
        arc(outside_end, at(outside, angle / 2), outside_start),
        line(outside_start, b),
        line(b, a),
    ]
    wire = cq.Wire.assembleEdges(edges)
    return cq.Solid.extrudeLinear(wire, [], (0, width, 0))


def build(spec, name):
    operation = spec["op"]
    methods = {
        "revolve": revolve,
        "sweep": sweep,
        "loft": loft,
        "draft_extrude": draft_extrude,
        "sheet_bend": sheet_bend,
        "sheet_fold": folded,
    }
    try:
        result = methods[operation](spec)
        check = BRepAlgoAPI_Check(result.wrapped, True, True)
    except (Standard_Failure, StdFail_NotDone, ValueError) as exc:
        raise ValueError(f"{operation.upper()}_GEOMETRY: {name}: {exc}") from exc
    if not check.IsValid():
        raise ValueError(
            f"{operation.upper()}_VALIDITY: {name}: invalid or self-intersecting solid"
        )
    return result


def flat_pattern(path, name, spec):
    if spec["op"] == "sheet_fold":
        return folded_flat(path, name, spec)
    first, second, width = (spec[key] for key in ("first_flange", "second_flange", "width"))
    allowance = math.radians(spec["angle_deg"]) * (
        spec["inside_radius"] + spec["k_factor"] * spec["thickness"]
    )
    length = first + allowance + second
    center = first + allowance / 2
    doc = ezdxf.new("R2010", units=ezdxf.units.MM)
    doc.layers.new("CUT")
    doc.layers.new("BEND_UP", dxfattribs={"color": 4})
    outline = [(0, 0), (length, 0), (length, width), (0, width)]
    model = doc.modelspace()
    model.add_lwpolyline(outline, close=True, dxfattribs={"layer": "CUT"})
    model.add_line((center, 0), (center, width), dxfattribs={"layer": "BEND_UP"})
    doc.saveas(path)
    reopened = ezdxf.readfile(path)
    outline_check = reopened.modelspace().query('LWPOLYLINE[layer=="CUT"]')
    bend_check = reopened.modelspace().query('LINE[layer=="BEND_UP"]')
    if (
        reopened.units != ezdxf.units.MM
        or len(outline_check) != 1
        or not outline_check[0].closed
        or list(outline_check[0].get_points("xy")) != outline
        or len(bend_check) != 1
        or tuple(bend_check[0].dxf.start) != (center, 0, 0)
        or tuple(bend_check[0].dxf.end) != (center, width, 0)
    ):
        raise ValueError(f"SHEET_FLAT_READBACK: {name}")
    return {
        "part": name,
        "flat_file": path.name,
        "sha256": sha(path),
        "units": "mm",
        "cut_layer": "CUT",
        "bend_layer": "BEND_UP",
        "flat_length_mm": length,
        "width_mm": width,
        "thickness_mm": spec["thickness"],
        "first_flange_mm": first,
        "second_flange_mm": second,
        "bend_allowance_mm": allowance,
        "bend_line_x_mm": center,
        "inside_radius_mm": spec["inside_radius"],
        "bend_angle_deg": spec["angle_deg"],
        "k_factor": spec["k_factor"],
    }
