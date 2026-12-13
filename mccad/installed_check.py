"""Inspect installed components in the reimported assembly, using the external frame as datum."""

from math import dist, isclose

import cadquery as cq

from .enclosure import NETS
from .instrument import BORE, Instrument
from .solids import extents, location, vertical_drop

TOL = 1e-5


def bores_in(shape):
    result = []
    for face in shape.Faces():
        if face.geomType() == "CYLINDER":
            axis = face._geomAdaptor()
            if abs(axis.Radius() - BORE / 2) < TOL:
                p = axis.Axis().Location()
                result.append((p.X(), p.Y()))
    return result


def obstruction(probe, others):
    a = extents(probe)
    for name, (shape, b) in others.items():
        if any(a[i] >= b[i + 3] - TOL or b[i] >= a[i + 3] - TOL for i in range(3)):
            continue
        common = probe.intersect(shape)
        if not common.isValid():
            raise ValueError("unresolved access probe")
        if any(s.Volume() > 1e-6 for s in common.Solids()):
            return name
    return None


def require_close(values, expected, error):
    if len(values) != len(expected) or any(
        abs(a - b) > TOL for a, b in zip(values, expected, strict=True)
    ):
        raise ValueError(error)


def inspect(spec: Instrument, objects, plan, properties):
    site = spec.site
    t = spec.sheet.thickness_mm
    plate = objects["plate"]
    require_close(extents(plate), (0, 0, 0, *site.spans, t), "panel datum")
    holes = bores_in(plate)
    if len(holes) != 2 * (spec.rail_bolts or 2) + site.channels * 4:
        raise ValueError("unexpected plate holes")
    metrics = spec.metrics()
    if not isclose(properties["mass_g"], metrics["system_mass_g"], rel_tol=1e-7):
        raise ValueError("assembly mass mismatch")
    blocks = {k: (shape, extents(shape)) for k, shape in objects.items()}
    width, depth = site.spans
    placements = spec.layout().candidate.parameters["placements"]
    units = []
    joints = []
    blocked = []
    for idx, p in enumerate(placements):
        key = p["id"]
        base = objects[key + "_base"]
        pose = location(plan["frame_poses"][key])
        vertical_drop(spec.housing, base.moved(pose.inverse))
        x, y, z, u, v, h = extents(base)
        # The rim has four 14 mm mounting feet. J1 projects another 2 mm in the exit direction.
        bx, by = p["x_mm"], p["y_mm"]
        require_close(
            [x, y, z, u, v, h],
            [
                bx + 2 * (site.exit_side == "left"),
                by + 2 * (site.exit_side == "front"),
                t,
                bx + p["width_mm"] - 2 * (site.exit_side == "right"),
                by + p["depth_mm"] - 2 * (site.exit_side == "rear"),
                t + spec.housing.height_mm,
            ],
            "base misses allocated envelope",
        )
        j1 = objects[key + "_j1"]
        lane = (idx + 0.5) * site.lane[0] + site.cable_offset_mm
        j = extents(j1)
        high = j[2] + 3
        if site.exit_side == "front":
            port = (lane, j[1], high)
            cable = cq.Solid.makeBox(16, j[1] + 1, 10, (lane - 8, -1, high - 5))
        elif site.exit_side == "rear":
            port = (lane, j[4], high)
            cable = cq.Solid.makeBox(16, depth - j[4] + 1, 10, (lane - 8, j[4], high - 5))
        elif site.exit_side == "left":
            port = (j[0], lane, high)
            cable = cq.Solid.makeBox(j[0] + 1, 16, 10, (-1, lane - 8, high - 5))
        else:
            port = (j[3], lane, high)
            cable = cq.Solid.makeBox(width - j[3] + 1, 16, 10, (j[3], lane - 8, high - 5))
        target = lane
        actual = j1.Center().x if site.horizontal else j1.Center().y
        side = {
            "front": j[1] - y + 2,
            "right": j[3] - u - 2,
            "rear": j[4] - v - 2,
            "left": j[0] - x + 2,
        }
        require_close(
            [actual, side[site.exit_side], j[5] - j[2]], [target, 0, 6], "connector axis mismatch"
        )
        if name := obstruction(cable, blocks):
            blocked.append({"device": key, "probe": "plug approach", "obstacle": name})
        feet = bores_in(base)
        if len(feet) != 4:
            raise ValueError("expected four through holes in flange")
        units.append(
            {
                "frame": key,
                "port_face_center_mm": port,
                "exit_side": site.exit_side,
                "pins_local_left_to_right": list(NETS),
                "pcb_vertical_drop": True,
                "plug_approach_mm": list(extents(cable)),
            }
        )
        for i in range(4):
            joint = f"{key}_joint_{i}"
            shank = objects[joint + "_bolt"]
            b = extents(shank)
            axis = ((b[0] + b[3]) / 2, (b[1] + b[4]) / 2)
            error = 0
            for group in (feet, holes):
                nearest = min(group, key=lambda point: dist(point, axis))
                error = max(error, dist(nearest, axis))
                group.remove(nearest)
            if error > TOL:
                raise ValueError("mounting axes do not coincide")
            # Compare actual head, washer, nut and flange planes with the nominal stack.
            require_close([b[2], b[5]], [t + 4 - spec.bolt_mm, t + 8], "bolt length or seating")
            for role, bottom, top in (
                ("upper", t + 3, t + 4),
                ("lower", -1, 0),
                ("nut", -3.75, -1),
            ):
                component = objects[joint + "_" + role]
                bounds = extents(component)
                require_close(
                    [component.Center().x, component.Center().y, bounds[2], bounds[5]],
                    [*axis, bottom, top],
                    "unseated or off-axis " + role,
                )
            # Probe top driver access and a nut socket while the panel is off the frame.
            for tool, low, height in (("driver", t + 8, 45), ("socket", -35, 34)):
                probe = cq.Solid.makeCylinder(5.5, height, (*axis, low))
                if name := obstruction(
                    probe, {k: v for k, v in blocks.items() if not k.startswith(joint + "_")}
                ):
                    blocked.append({"joint": joint, "probe": tool, "obstacle": name})
            joints.append(
                {
                    "id": joint,
                    "axis_mm": axis,
                    "axis_error_mm": error,
                    "tail_mm": -3.75 - b[2],
                    "below_mm": -b[2],
                }
            )
    from .rails import points

    frame = points(width, depth, spec.rail_bolts or 2)
    if spec.rail_bolts:
        for j in range(2):
            strip = objects[f"frame_rail_{j}"]
            y = j * (depth - 12)
            require_close(extents(strip), (0, y, -3, width, y + 12, 0), "rail datum")
            axes = sorted(bores_in(strip))
            if len(axes) != spec.rail_bolts:
                raise ValueError("rail bore count")
            for a, p in zip(axes, sorted(frame[j::2]), strict=True):
                require_close(a, p, "rail bore position")
        for index, axis in enumerate(frame):
            joint = f"frame_joint_{index}"
            for role, low, high in (
                ("bolt", t + 1 - spec.bolt_mm, t + 5),
                ("upper", t, t + 1),
                ("lower", -4, -3),
                ("nut", -6.75, -4),
            ):
                k = joint + "_" + role
                b = extents(objects[k])
                require_close(
                    ((b[0] + b[3]) / 2, (b[1] + b[4]) / 2, b[2], b[5]),
                    (*axis, low, high),
                    "frame stack position",
                )
            for tool, low, height in (("driver", t + 5, 45), ("socket", -38, 34)):
                probe = cq.Solid.makeCylinder(5.5, height, (*axis, low))
                if name := obstruction(
                    probe, {k: v for k, v in blocks.items() if not k.startswith(joint + "_")}
                ):
                    blocked.append({"joint": joint, "probe": tool, "obstacle": name})
            joints.append(
                {
                    "id": joint,
                    "axis_mm": axis,
                    "axis_error_mm": 0,
                    "tail_mm": spec.bolt_mm - t - 7.75,
                    "below_mm": spec.bolt_mm - t - 1,
                }
            )
    for x, y in frame:
        nearest = min(holes, key=lambda point: dist(point, (x, y)))
        require_close(nearest, [x, y], "frame holes do not match external interface")
        holes.remove(nearest)
    return {
        "units": units,
        "joints": joints,
        "obstructions": blocked,
        "max_above_mm": max(b[5] for _, b in blocks.values()) - t,
        "max_below_mm": -min(b[2] for _, b in blocks.values()),
    }
