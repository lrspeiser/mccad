"""Exact parallel-axis sheet folds and their K-factor flat layouts."""

import csv
import math

import cadquery as cq
import ezdxf

from .packages import sha


def tangent(angle):
    return cq.Vector(math.cos(angle), 0, math.sin(angle))


def normal(angle):
    return tangent(angle + math.pi / 2)


def hole_area(spec):
    return sum(math.pi * hole["radius"] ** 2 for hole in spec.get("holes", ()))


def folded(spec):
    """Extrude the bounded XZ section, then cut each hole normal to its own flange."""
    width, thickness = spec["width"], spec["thickness"]
    half = thickness / 2
    center = cq.Vector(0, 0, half)
    angle = 0.0
    sides = (1, -1)
    skins = {side: [] for side in sides}
    stations = []
    start = {side: center + normal(0) * (side * half) for side in sides}
    midline_length = 0.0

    for i, flange in enumerate(spec["flanges"]):
        direction, perpendicular = tangent(angle), normal(angle)
        stations.append((center, direction, perpendicular))
        straight = flange["length"]
        end = center + direction * straight
        for side in sides:
            offset = perpendicular * (side * half)
            skins[side].append(cq.Edge.makeLine(center + offset, end + offset))
        center = end
        midline_length += straight
        if i == len(spec["bends"]):
            break

        bend = spec["bends"][i]
        turn = math.radians(bend["angle_deg"])
        sign = math.copysign(1, turn)
        mid_radius = bend["inside_radius"] + half
        axis = center + perpendicular * (sign * mid_radius)
        midline_length += abs(turn) * mid_radius
        for side in sides:
            radius = mid_radius - sign * side * half
            a, b, c = (
                axis - normal(angle + step * turn) * (sign * radius) for step in (0.0, 0.5, 1.0)
            )
            skins[side].append(cq.Edge.makeThreePointArc(a, b, c))
        angle += turn
        center = axis - normal(angle) * (sign * mid_radius)

    cap = cq.Edge.makeLine(skins[1][-1].endPoint(), skins[-1][-1].endPoint())
    initial = cq.Edge.makeLine(start[-1], start[1])
    outline = cq.Wire.assembleEdges([*skins[1], cap, *reversed(skins[-1]), initial])
    solid = cq.Solid.extrudeLinear(outline, [], (0, width, 0))

    cutters = []
    for hole in spec.get("holes", ()):
        origin, direction, perpendicular = stations[hole["flange"] - 1]
        center = origin + direction * hole["offset"] + cq.Vector(0, hole["across"], 0)
        cutters.append(
            cq.Solid.makeCylinder(
                hole["radius"], thickness, center - perpendicular * half, perpendicular
            )
        )
    if cutters:
        solid = solid.cut(*cutters)
    expected = thickness * (width * midline_length - hole_area(spec))
    if len(solid.Solids()) != 1 or not math.isclose(
        solid.Volume(), expected, rel_tol=1e-7, abs_tol=1e-7
    ):
        raise ValueError(
            "folded volume or solid count disagrees with the strip and hole dimensions"
        )
    return solid


def layout(spec):
    width, thickness = spec["width"], spec["thickness"]
    cursor = 0.0
    flanges, bends = [], []
    for i, flange in enumerate(spec["flanges"], start=1):
        start = cursor
        cursor += flange["length"]
        flanges.append({"flange": i, "start_x_mm": start, "end_x_mm": cursor})
        if i > len(spec["bends"]):
            break
        bend = spec["bends"][i - 1]
        allowance = math.radians(abs(bend["angle_deg"])) * (
            bend["inside_radius"] + bend["k_factor"] * thickness
        )
        bends.append(
            {
                "bend": i,
                "angle_deg": bend["angle_deg"],
                "inside_radius_mm": bend["inside_radius"],
                "k_factor": bend["k_factor"],
                "allowance_mm": allowance,
                "start_x_mm": cursor,
                "line_x_mm": cursor + allowance / 2,
                "end_x_mm": cursor + allowance,
                "layer": "BEND_UP" if bend["angle_deg"] > 0 else "BEND_DOWN",
            }
        )
        cursor += allowance
    holes = [
        {
            "flange": hole["flange"],
            "x_mm": flanges[hole["flange"] - 1]["start_x_mm"] + hole["offset"],
            "y_mm": hole["across"],
            "radius_mm": hole["radius"],
        }
        for hole in spec.get("holes", ())
    ]
    return {
        "flat_length_mm": cursor,
        "width_mm": width,
        "thickness_mm": thickness,
        "flanges": flanges,
        "bends": bends,
        "holes": holes,
    }


def flat_pattern(path, name, spec):
    data = layout(spec)
    length, width, thickness = (data[key] for key in ("flat_length_mm", "width_mm", "thickness_mm"))
    outline = [(0, 0), (length, 0), (length, width), (0, width)]
    doc = ezdxf.new("R2010", units=ezdxf.units.MM)
    for layer, color in (("CUT", 7), ("BEND_UP", 4), ("BEND_DOWN", 6)):
        doc.layers.new(layer, dxfattribs={"color": color})
    model = doc.modelspace()
    model.add_lwpolyline(outline, close=True, dxfattribs={"layer": "CUT"})
    wanted_holes = [(h["x_mm"], h["y_mm"], h["radius_mm"]) for h in data["holes"]]
    for x, y, r in wanted_holes:
        model.add_circle((x, y), r, dxfattribs={"layer": "CUT"})
    wanted_bends = [(b["layer"], b["line_x_mm"]) for b in data["bends"]]
    for layer, x in wanted_bends:
        model.add_line((x, 0), (x, width), dxfattribs={"layer": layer})
    doc.saveas(path)

    read_dxf = ezdxf.readfile(path)
    model = read_dxf.modelspace()
    loops = list(model.query('LWPOLYLINE[layer=="CUT"]'))
    circles = [
        (c.dxf.center.x, c.dxf.center.y, c.dxf.radius) for c in model.query('CIRCLE[layer=="CUT"]')
    ]
    lines = [
        (line.dxf.layer, line.dxf.start.x)
        for line in model.query("LINE")
        if tuple(line.dxf.start) == (line.dxf.end.x, 0, 0)
        and tuple(line.dxf.end) == (line.dxf.start.x, width, 0)
    ]
    if (
        read_dxf.units != ezdxf.units.MM
        or len(model) != 1 + len(wanted_holes) + len(wanted_bends)
        or len(loops) != 1
        or not loops[0].closed
        or list(loops[0].get_points("xy")) != outline
        or circles != wanted_holes
        or lines != wanted_bends
    ):
        raise ValueError(f"SHEET_FLAT_READBACK: {name}")

    blank = cq.Solid.makeBox(length, width, thickness)
    if wanted_holes:
        blank = blank.cut(
            *(cq.Solid.makeCylinder(r, thickness, (x, y, 0)) for x, y, r in wanted_holes)
        )
    step = path.with_suffix(".step")
    cq.exporters.export(blank, str(step))
    solids = cq.importers.importStep(str(step)).solids().vals()
    area = length * width - hole_area(spec)
    if (
        len(solids) != 1
        or not solids[0].isValid()
        or not math.isclose(solids[0].Volume(), area * thickness, rel_tol=1e-7, abs_tol=1e-7)
    ):
        raise ValueError(f"SHEET_FLAT_STEP_READBACK: {name}")
    schedule = path.with_name(path.stem + "-bends.csv")
    with schedule.open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(data["bends"][0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(data["bends"])
    return data | {
        "version": "sheet-fold-flat.v1",
        "part": name,
        "flat_file": path.name,
        "sha256": sha(path),
        "flat_step": step.name,
        "flat_step_sha256": sha(step),
        "bend_schedule": schedule.name,
        "bend_schedule_sha256": sha(schedule),
        "units": "mm",
        "cut_layer": "CUT",
        "cut_area_mm2": area,
    }
