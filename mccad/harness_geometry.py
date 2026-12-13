"""Check tangent circular bends and exact swept cable and connector service bodies."""

import json
import math
import sys
from itertools import pairwise
from pathlib import Path

import cadquery as cq

from .assembly_edit import Pose
from .exchange import components, read
from .packages import save, sha
from .pcb_geometry import deliver, envelope_frame, overlap
from .solids import readback

CABLE = "harness_cable"
PLUG = "harness_plug"
TOL = 1e-6


def vector(p):
    return cq.Vector(*p) if not isinstance(p, cq.Vector) else p


def turn(point, incoming, outgoing, radius):
    dot = min(1.0, max(-1.0, incoming.dot(outgoing)))
    angle = math.acos(dot)
    if angle < 1e-6:
        return None
    if math.pi - angle < 1e-5:
        raise ValueError("A bend reverses direction at one point")
    trim = radius * math.tan(angle / 2)
    start, end = point - incoming * trim, point + outgoing * trim
    center = start + (outgoing - incoming * dot).normalized() * radius
    mid = center + ((start - center) + (end - center)).normalized() * radius
    return {
        "trim": trim,
        "edge": cq.Edge.makeThreePointArc(start, mid, end),
        "start": start,
        "end": end,
        "degrees": math.degrees(angle),
    }


def make_route(points, start_dir, end_dir, radius, diameter):
    segments = [b - a for a, b in pairwise(points)]
    if any(seg.Length <= TOL for seg in segments):
        raise ValueError("Adjacent cable waypoints coincide")
    axes = [row.normalized() for row in segments]
    if axes[0].dot(start_dir) < 1 - 1e-6 or axes[-1].dot(end_dir) < 1 - 1e-6:
        raise ValueError(
            "The first and last straight segments must follow the connector directions"
        )
    bends = [
        None,
        *(turn(p, a, b, radius) for p, a, b in zip(points[1:-1], axes[:-1], axes[1:], strict=True)),
        None,
    ]
    edges = []
    for index, length in enumerate(segments):
        first, second = bends[index : index + 2]
        if (first["trim"] if first else 0) + (
            second["trim"] if second else 0
        ) >= length.Length - TOL:
            raise ValueError("Adjacent bends consume the available straight length")
        edges.append(
            cq.Edge.makeLine(
                first["end"] if first else points[index],
                second["start"] if second else points[index + 1],
            )
        )
        if second:
            edges.append(second["edge"])
    route = cq.Wire.assembleEdges(edges)
    if not route.isValid():
        raise ValueError("Cable centerline did not produce a valid wire")
    swept = cq.Solid.sweep(cq.Wire.makeCircle(diameter / 2, points[0], start_dir), [], route)
    solids = swept.Solids()
    if (
        len(solids) != 1
        or not solids[0].isValid()
        or not math.isclose(
            swept.Volume(),
            math.pi * (diameter / 2) ** 2 * route.Length(),
            rel_tol=1e-5,
            abs_tol=1e-5,
        )
    ):
        raise ValueError("Cable sweep failed or overlaps itself")
    info = [
        {
            "angle_deg": row["degrees"],
            "radius_mm": radius,
            "start_mm": row["start"].toTuple(),
            "end_mm": row["end"].toTuple(),
        }
        for row in bends
        if row
    ]
    return route, solids[0], info


def placed_site(root, expected):
    placed = {}
    for _, _, names, location, solid in components(read(root / "site.step")):
        key = names[-1]
        if key in placed or key in (PLUG, CABLE) or len(solid.Solids()) != 1 or not solid.isValid():
            raise ValueError("Harness needs distinct, valid STEP solid occurrences")
        placed[key] = solid.moved(location)
    if len(placed) != expected:
        raise ValueError("Upstream STEP changed occurrence count")
    return placed


def plug_frame(board, mapping, spec):
    envelope = next((row for row in mapping["envelopes"] if row["ref"] == spec["footprint"]), None)
    if not envelope or not envelope["access"]:
        raise ValueError(
            "Specify connector access in the upstream board fit before routing a harness"
        )
    loc, center, size, (axis, sign) = envelope_frame(board, envelope, mapping["board_datum_mm"])
    combined = Pose.model_validate(mapping["board_pose"]).location() * loc
    face = list(center)
    face[axis] += sign * size[axis] / 2
    along = face.copy()
    along[axis] += sign
    a, b = (cq.Vertex.makeVertex(*p).moved(combined).Center() for p in (face, along))
    return a, (b - a).normalized()


def issues_at(shape, site, subject, target_clearance, *, contact=None):
    issues, nearest = [], None
    for name, body in site.items():
        volume = overlap(shape, body)
        if volume > TOL:
            issues.append(
                {
                    "code": subject + "_interference",
                    "occurrences": [subject, name],
                    "overlap_mm3": volume,
                }
            )
            nearest = 0.0
            continue
        if name == contact:
            continue
        distance = shape.distance(body)
        nearest = distance if nearest is None else min(nearest, distance)
        if distance < target_clearance - TOL:
            issues.append(
                {
                    "code": subject + "_clearance",
                    "occurrences": [subject, name],
                    "clearance_mm": distance,
                }
            )
    return issues, nearest


def run(root):
    data = json.loads((root / "harness-input.json").read_text())
    fit = json.loads((root / "upstream-ecad-fit.json").read_text())
    board = json.loads((root / "upstream-board.json").read_text())
    request = data["request"]
    site = placed_site(root, data["solids"])
    mate, axis = plug_frame(board, fit["mapping"], request)
    contact = "pcb_" + request["footprint"]
    plug = request["plug"]
    radius, length = plug["diameter_mm"] / 2, plug["length_mm"]
    plug_body = cq.Solid.makeCylinder(radius, length, mate, axis)
    service = cq.Solid.makeCylinder(radius, length + plug["service_travel_mm"], mate, axis)
    plug_issues, plug_gap = issues_at(service, site, PLUG, request["clearance_mm"], contact=contact)
    plug_issues += data["pin_issues"]
    if fit["status"] != "clear":
        plug_issues.append({"code": "upstream_fit_unresolved", "occurrences": []})
    source = mate + axis * length
    end = vector(request["remote"]["at_mm"])
    end_dir = vector(request["remote"]["entry_direction"]).normalized()
    options, built = [], {}
    for choice in request["routes"]:
        ident, bend_radius = choice["id"], choice["bend_radius_mm"]
        row = {
            "id": ident,
            "issues": plug_issues.copy(),
            "bend_radius_mm": bend_radius,
            "length_mm": None,
            "nearest_clearance_mm": None,
        }
        options.append(row)
        try:
            waypoints = [source, *map(vector, choice["via_mm"]), end]
            route, cable, bends = make_route(
                waypoints, axis, end_dir, bend_radius, request["bundle_od_mm"]
            )
        except (ValueError, RuntimeError) as error:
            row["issues"].append({"code": "invalid_route", "occurrences": [], "detail": str(error)})
            continue
        if bends and bend_radius < request["minimum_bend_radius_mm"]:
            row["issues"].append(
                {
                    "code": "bend_radius_below_limit",
                    "occurrences": [CABLE],
                    "actual_mm": bend_radius,
                    "required_mm": request["minimum_bend_radius_mm"],
                }
            )
        issues, gap = issues_at(cable, site, CABLE, request["clearance_mm"])
        if overlap(cable, plug_body) > TOL:
            issues.append({"code": "cable_reenters_plug", "occurrences": [CABLE, PLUG]})
        row.update(
            length_mm=route.Length(),
            nearest_clearance_mm=gap,
            bends=bends,
            centerline_mm=[point.toTuple() for point in waypoints],
        )
        row["issues"].extend(issues)
        built[ident] = (route, cable)
    usable = [row for row in options if row["id"] in built]
    selected = (
        min(usable, key=lambda row: (len(row["issues"]), row["length_mm"], row["id"]))
        if usable
        else None
    )
    kinds = {
        key: "board"
        if key == "pcb_board"
        else "component"
        if key.startswith("pcb_")
        else "mechanical"
        for key in site
    }
    site[PLUG], kinds[PLUG] = plug_body, "plug"
    if selected:
        kinds[CABLE] = "cable"
        for option in usable:
            route, cable = built[option["id"]]
            if option is selected:
                route.exportStep(str(root / "centerline.step"))
                cable.exportStep(str(root / "harness.step"))
                readback(root / "harness.step", {CABLE: cable})
                stem = "assembly"
            else:
                stem = "route-" + option["id"]
            generated = deliver(root, site | {CABLE: cable}, kinds, basename=stem)
            option.update(viewer_file=stem + ".glb", step_file=stem + ".step")
            if option is selected:
                view = generated
    else:
        view = deliver(root, site, kinds)
    save(
        root,
        "harness-fit.json",
        {
            "status": "clear" if selected and not selected["issues"] else "blocked",
            "selected": selected["id"] if selected else None,
            "candidates": options,
            "centerline_length_mm": selected["length_mm"] if selected else None,
            "plug_service_travel_mm": plug["service_travel_mm"],
            "plug_service_min_gap_mm": plug_gap,
            "connector_mate_mm": mate.toTuple(),
            "cable_exit_mm": source.toTuple(),
            "cable_axis": axis.toTuple(),
            "source": data["source"],
            "viewer": view,
            "assembly_step_sha256": sha(root / "assembly.step"),
        },
    )


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        run(folder)
    except (ValueError, ArithmeticError, RuntimeError) as error:
        save(folder, "harness-fit.json", {"diagnostic": str(error)})
