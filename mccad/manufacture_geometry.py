"""Offline geometry worker for part drawings and validated, through-cut profiles."""

import json
import math
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import cadquery as cq
import ezdxf
from pypdf import PdfReader

from .drawing_geometry import VIEWS, analyze, section_dxf, view_edges
from .drawing_pdf import SheetWriter
from .packages import save


def circle_table(solid):
    """Full circular edges, with native station and diameter. No inferred threads or depths."""
    rows = set()
    for edge in solid.Edges():
        if edge.geomType() != "CIRCLE" or not edge.IsClosed():
            continue
        circle = edge._geomAdaptor().Circle()
        axis = circle.Axis().Direction().Coord()
        normal = next((a for a, v in zip("XYZ", axis, strict=True) if abs(v) > 1 - 1e-10), None)
        if normal:
            x, y, z = circle.Location().Coord()
            rows.add((normal, round(x, 6), round(y, 6), round(z, 6), round(2 * circle.Radius(), 6)))
    return sorted(rows)


def stations(writer, spec, info, rows):
    from .drawing_pdf import MARGIN, RIGHT, TEAL, fmt

    for i in range(0, len(rows), 20):
        writer.header(spec["title"] + "  /  Diameters", "NATIVE COORDINATES  /  FULL CIRCLES")
        writer.text(
            MARGIN,
            694,
            "Each row locates a circular edge by its centre in the part frame. Check the STEP model for shoulders, tapers and tool access.",
            12,
        )
        columns = (MARGIN, 224, 420, 616, 812)
        for x, name in zip(
            columns, ("NORMAL AXIS", "CENTRE X", "CENTRE Y", "CENTRE Z", "DIAMETER"), strict=True
        ):
            writer.text(x, 647, name, 12, ink=TEAL, bold=True)
        for index, (axis, *values) in enumerate(rows[i : i + 20]):
            y = 614 - index * 24
            for x, value in zip(columns, [axis, *map(fmt, values)], strict=True):
                writer.text(x, y, value)
            writer.line(MARGIN, y - 7, RIGHT, y - 7, weight=0.35)
        writer.text(
            MARGIN,
            89,
            "Nominal geometry only. Confirm stock, datums, fits, surface finish and tolerances before machining.",
            11,
        )
        writer.footer(info)


def drawing(path, part, solid, job, notes):
    spec = {"part": part, "checks": [], "section": None, "title": job["label"], "notes": notes}
    info, _, _ = analyze(spec, 1, {part: solid}, [])
    rows = circle_table(solid) if job["process"] in {"lathe", "mill", "supplier"} else []
    pages = 1 + math.ceil(len(rows) / 20) + max(1, math.ceil(len(info["openings"]) / 24))
    writer = SheetWriter(
        path, {"kind": "native", "project": job["project"], "revision": job["revision"]}, pages
    )
    writer.model(spec, info, {view: view_edges(solid, view, True) for view in VIEWS})
    writer.openings(spec, info)
    stations(writer, spec, info, rows)
    writer.finish()
    if len(PdfReader(path).pages) != pages:
        raise ValueError("Check drawing pages before exporting.")


def through_profile(solid):
    """Prove extrusion equality along the stock's thin axis, including all inner loops."""
    box = solid.BoundingBox()
    axis = min(range(3), key=[box.xlen, box.ylen, box.zlen].__getitem__)
    if axis == 0:
        solid = solid.rotate((0, 0, 0), (0, 1, 0), -90)
    elif axis == 1:
        solid = solid.rotate((0, 0, 0), (1, 0, 0), 90)
    bounds = solid.BoundingBox()
    solid = solid.translate((-bounds.xmin, -bounds.ymin, -bounds.zmin))
    height = bounds.zlen
    tolerance = max(1e-7, solid.Volume() * 1e-9)
    for face in solid.Faces():
        if (
            face.geomType() != "PLANE"
            or face.normalAt().z < 1 - 1e-10
            or abs(face.Center().z - height) > 1e-5
        ):
            continue
        if abs(face.Area() * height - solid.Volume()) > tolerance:
            continue
        if any(e.geomType() not in {"LINE", "CIRCLE"} for e in face.Edges()):
            continue
        flat = face.translate((0, 0, -face.Center().z))
        check = cq.Solid.extrudeLinear(flat.outerWire(), flat.innerWires(), (0, 0, height))
        if (
            check.isValid()
            and check.cut(solid).Volume() <= tolerance
            and solid.cut(check).Volume() <= tolerance
        ):
            return flat, height
    raise ValueError(
        "No verified through-cut profile. Pockets, tapers or curved walls need a STEP file or a redesigned flat part."
    )


def cut_svg(dxf, output):
    # Keep arcs analytic. DXF angles use counterclockwise, y-up coordinates.
    doc = ezdxf.readfile(dxf)
    if doc.units != ezdxf.units.MM:
        raise ValueError("Cut drawing must be in mm.")
    from ezdxf import bbox

    entities = list(doc.modelspace())
    bounds = bbox.extents(entities)
    x, y, _ = bounds.extmin
    w, h, _ = bounds.size
    if not entities or min(w, h) <= 0:
        raise ValueError("No closed profile found.")

    def n(v):
        return f"{v:.9f}".rstrip("0").rstrip(".")

    def point(p):
        return n(p[0]) + " " + n(p[1])

    svg = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width=n(w) + "mm",
        height=n(h) + "mm",
        viewBox=f"0 0 {n(w)} {n(h)}",
    )
    group = ET.SubElement(
        svg,
        "g",
        {
            "transform": f"translate({n(-x)} {n(y + h)}) scale(1 -1)",
            "fill": "none",
            "stroke": "black",
            "stroke-width": "0.01",
        },
    )
    # DXF line/arc entity order is not guaranteed. Join endpoints, reverse arc
    # sweep on reversed segments and reject any open or ambiguous contour.
    edges = []
    for e in entities:
        if e.dxftype() == "LINE":
            edges.append((e.dxf.start, e.dxf.end, None))
        elif e.dxftype() == "LWPOLYLINE" and e.closed and not e.has_arc:
            ET.SubElement(group, "polygon", points=" ".join(point(p) for p in e.get_points("xy")))
        elif e.dxftype() == "CIRCLE":
            c = e.ocs().to_wcs(e.dxf.center)
            ET.SubElement(group, "circle", cx=n(c.x), cy=n(c.y), r=n(e.dxf.radius))
        elif e.dxftype() == "ARC":
            edges.append((e.start_point, e.end_point, e))
        else:
            raise ValueError("Unsupported edge in cut profile.")
    while edges:
        start, end, arc = edges.pop()
        commands = ["M " + point(start)]
        reverse = False
        while True:
            if arc is None:
                commands.append("L " + point(end))
            else:
                r = n(arc.dxf.radius)
                large = int((arc.dxf.end_angle - arc.dxf.start_angle) % 360 > 180)
                sweep = int((arc.dxf.extrusion.z > 0) != reverse)
                commands.append(f"A {r} {r} 0 {large} {sweep} {point(end)}")
            if math.dist(start, end) < 1e-6:
                break
            matches = [
                (i, bool(j))
                for i, edge in enumerate(edges)
                for j in range(2)
                if math.dist(edge[j], end) < 1e-6
            ]
            if len(matches) != 1:
                raise ValueError("Cut profile has an open or ambiguous endpoint.")
            i, reverse = matches[0]
            a, b, arc = edges.pop(i)
            end = a if reverse else b
        ET.SubElement(group, "path", d=" ".join(commands) + " Z")
    ET.ElementTree(svg).write(output, encoding="utf-8", xml_declaration=True)


def generate(root):
    job = json.loads((root / "job.json").read_text())
    key = job["part"]
    out = root / "files"
    parts = cq.importers.importStep(str(root / "source.step")).solids().vals()
    if len(parts) != 1 or not parts[0].isValid():
        raise ValueError("Choose one valid solid.")
    solid = parts[0]
    box = solid.BoundingBox()
    info = {
        "size_mm": [round(v, 5) for v in (box.xlen, box.ylen, box.zlen)],
        "volume_mm3": round(solid.Volume(), 5),
    }
    mode = job["process"]
    notes = job["notes"]
    flat = job["flat"]
    if mode in {"laser", "waterjet", "router", "sheet", "supplier", "review"}:
        profile = out / (key + ".dxf")
        if flat:
            doc = ezdxf.readfile(root / "flat.dxf")
            for entity in list(doc.modelspace()):
                if entity.dxf.layer != "CUT":
                    doc.modelspace().delete_entity(entity)
            if not len(doc.modelspace()):
                raise ValueError("Missing flat pattern CUT layer.")
            doc.saveas(profile)
            info["thickness_mm"] = flat["thickness_mm"]
            holes = flat.get("holes", [])
            length, width = flat["flat_length_mm"], flat["width_mm"]
            info["blank_area_mm2"] = length * width
            info["cut_length_mm"] = round(
                2 * (length + width) + sum(math.tau * h["radius_mm"] for h in holes), 6
            )
            info["contours"] = 1 + len(holes)
            notes += ["Formed part. Use the separate bend layout and verify bend allowance."]
            for bend in flat.get("bends") or [flat]:
                notes.append(
                    f"{bend.get('layer', flat.get('bend_layer', 'Bend'))} at X {bend.get('line_x_mm', flat.get('bend_line_x_mm'))} mm, {bend.get('angle_deg', flat.get('bend_angle_deg'))} deg."
                )
        else:
            try:
                face, thickness = through_profile(solid)
                section_dxf(profile, face)
                info["thickness_mm"] = round(thickness, 6)
                bounds = face.BoundingBox()
                info["blank_area_mm2"] = round(bounds.xlen * bounds.ylen, 6)
                info["cut_length_mm"] = round(sum(e.Length() for e in face.Edges()), 6)
                info["contours"] = len(face.Wires())
            except ValueError as error:
                profile.unlink(missing_ok=True)
                if mode in {"laser", "waterjet", "sheet"}:
                    raise
                info["profile_issue"] = str(error)
        if profile.exists() and mode in {"laser", "supplier"}:
            cut_svg(profile, out / (key + ".svg"))
        if mode == "review":
            profile.unlink(missing_ok=True)
    if mode in {"mill", "lathe", "sheet", "mold", "supplier"}:
        drawing(out / (key + ".pdf"), key, solid, job, notes[:8])
    save(root, "result.json", info)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        generate(folder)
    except ValueError as error:
        save(folder, "result.json", {"error": str(error)})
