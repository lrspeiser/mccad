"""Measure site axes, plate ligaments and tool access in the joint coordinate frame."""

import math

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Surface

from .solids import collisions, extents

TOL = 1e-5


def full_cylinders(shape):
    """Extract aligned, full cylindrical walls and their material orientation."""
    result = []
    for face in shape.Faces():
        if face.geomType() != "CYLINDER":
            continue
        surf = BRepAdaptor_Surface(face.wrapped, True)
        cylinder = surf.Cylinder()
        axis = cylinder.Axis().Direction()
        u0, u1, v0, v1 = face._uvBounds()
        if abs(abs(axis.Z()) - 1) > 1e-8 or abs((u1 - u0) - math.tau) > 1e-7:
            continue
        normal, point = face.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
        x, y, _ = cylinder.Location().Coord()
        inside = normal.x * (point.x - x) + normal.y * (point.y - y) < 0
        limits = extents(face)
        result.append(
            {
                "xy_mm": [x, y],
                "diameter_mm": 2 * cylinder.Radius(),
                "lower_mm": limits[2],
                "upper_mm": limits[5],
                "internal": inside,
            }
        )
    return result


def centered(cylinders, xy, *, internal, maximum_offset, diameter=None, spans=None):
    candidates = []
    for cyl in cylinders:
        if cyl["internal"] != internal:
            continue
        if diameter is not None and abs(cyl["diameter_mm"] - diameter) > TOL:
            continue
        if spans is not None and (
            cyl["lower_mm"] > spans[0] + TOL or cyl["upper_mm"] < spans[1] - TOL
        ):
            continue
        distance = math.dist(xy, cyl["xy_mm"])
        if distance <= maximum_offset:
            candidates.append((distance, cyl))
    candidates.sort(key=lambda c: c[0])
    if not candidates or (len(candidates) > 1 and candidates[1][0] - candidates[0][0] <= TOL):
        return None
    return candidates[0][1]


def section_boundaries(shape, height):
    return [
        (face.outerWire(), face.innerWires())
        for face in cq.Workplane("XY").add(shape).section(height).val().Faces()
    ]


def bore_ligament(sections, bore):
    x, y = bore["xy_mm"]
    radius = bore["diameter_mm"] / 2
    expected = (x - radius, y - radius, x + radius, y + radius)
    for outer, inners in sections:
        for index, wire in enumerate(inners):
            box = extents(wire)
            if max(abs(a - b) for a, b in zip((*box[:2], *box[3:5]), expected, strict=True)) <= TOL:
                return min(
                    wire.distance(other) for other in [outer, *inners[:index], *inners[index + 1 :]]
                )
    return None


def seat_faces(shape, height, sign):
    return [
        face
        for face in shape.Faces()
        if face.geomType() == "PLANE"
        and abs(face.Center().z - height) <= TOL
        and sign * face.normalAt().z >= 1 - 1e-8
    ]


def seating_area(a, b, height):
    return sum(
        upper.intersect(lower).Area()
        for upper in seat_faces(a, height, -1)
        for lower in seat_faces(b, height, 1)
    )


def tool_blockers(shape, posed, ignored):
    bounds = extents(shape)
    blockers = []
    for name, other in posed.items():
        if name == ignored:
            continue
        box = extents(other)
        if any(min(bounds[i + 3], box[i + 3]) - max(bounds[i], box[i]) <= TOL for i in range(3)):
            continue
        hit = collisions({"tool": shape, "blocker": other})
        if hit:
            blockers.append({"occurrence": name, "volume_mm3": hit[0]["volume_mm3"]})
    return blockers


def inspect(case, shapes):
    frame = case.frame
    plane = cq.Plane(frame.origin_mm, xDir=frame.x_axis, normal=frame.normal)
    posed = {key: plane.toLocalCoords(shape) for key, shape in shapes.items()}
    names = [case.lower.occurrence, case.upper.occurrence]
    names.extend(name for site in case.sites for name in (site.bolt, site.nut) if name)
    bad = [name for name in names if not posed[name].isValid() or len(posed[name].Solids()) != 1]
    if bad:
        return {
            "site_count": 0,
            "grip_mm": None,
            "sites": [],
            "issues": [{"code": "INVALID_JOINT_SOLID", "occurrences": bad}],
            "complete": False,
            "passed": False,
        }
    members = [case.lower, case.upper]
    measured = []
    for member, seat_index in zip(members, (5, 2), strict=True):
        shape = posed[member.occurrence]
        box = extents(shape)
        thickness = box[5] - box[2]
        measured.append(
            {
                "spec": member,
                "box": box,
                "thickness_mm": thickness,
                "cylinders": full_cylinders(shape),
                "boundaries": section_boundaries(shape, (box[2] + box[5]) / 2),
                "seat_mm": box[seat_index],
            }
        )
    grip = [measured[0]["box"][2], measured[1]["box"][5]]
    seats = all(
        abs(row["seat_mm"]) < TOL and row["thickness_mm"] > row["spec"].thickness_minus_mm
        for row in measured
    )
    interface_area = seating_area(posed[case.upper.occurrence], posed[case.lower.occurrence], 0)
    seats = seats and interface_area > TOL
    data = []
    assigned = set()
    for site in case.sites:
        bolt = posed[site.bolt]
        bolt_box = extents(bolt)
        xy = site.xy_mm
        designation = case.bolts
        match_window = min(6, designation.diameter_mm / 2)
        shank = centered(
            full_cylinders(bolt),
            xy,
            internal=False,
            maximum_offset=match_window,
            diameter=designation.diameter_mm,
            spans=grip,
        )
        fit = []
        issues = []
        if not shank:
            issues.append({"code": "UNRESOLVED_SHANK", "occurrences": [site.bolt]})
        axis = shank["xy_mm"] if shank else xy
        for row in measured:
            spec, box = row["spec"], row["box"]
            key = spec.occurrence
            bore = centered(
                row["cylinders"],
                axis,
                internal=True,
                maximum_offset=match_window,
                spans=[box[2], box[5]],
            )
            if not bore:
                issues.append({"code": "UNRESOLVED_THROUGH_BORE", "occurrences": [key, site.bolt]})
                continue
            identity = (key, *bore["xy_mm"])
            if identity in assigned:
                issues.append({"code": "BORE_USED_TWICE", "occurrences": [key, site.bolt]})
            assigned.add(identity)
            offset = math.dist(axis, bore["xy_mm"])
            nominal = (bore["diameter_mm"] - designation.diameter_mm) / 2 - offset
            retained = (
                nominal
                - (designation.diameter_plus_mm + spec.bore_diameter_minus_mm) / 2
                - spec.radial_position_error_mm
            )
            ligament = bore_ligament(row["boundaries"], bore)
            fit_row = {
                "occurrence": key,
                "bore_center_mm": bore["xy_mm"],
                "bore_mm": bore["diameter_mm"],
                "offset_mm": offset,
                "radial_gap_mm": nominal,
                "radial_gap_with_tolerance_mm": retained,
                "minimum_gap_mm": case.min_radial_clearance_mm,
                "ligament_mm": ligament,
                "required_ligament_mm": spec.min_ligament_mm,
                "thickness_mm": row["thickness_mm"],
                "minimum_thickness_mm": row["thickness_mm"] - spec.thickness_minus_mm,
            }
            fit.append(fit_row)
            if retained + TOL < case.min_radial_clearance_mm:
                issues.append(
                    {
                        "code": "BORE_CLEARANCE",
                        "occurrences": [key, site.bolt],
                        "actual_mm": retained,
                        "required_mm": case.min_radial_clearance_mm,
                    }
                )
            if ligament is None or ligament + TOL < spec.min_ligament_mm:
                issues.append(
                    {
                        "code": "EDGE_LIGAMENT",
                        "occurrences": [key, site.bolt],
                        "actual_mm": ligament,
                        "required_mm": spec.min_ligament_mm,
                    }
                )
            if overlap := collisions({site.bolt: bolt, key: posed[key]}):
                issues.append(
                    {
                        "code": "BOLT_SOLID_INTERFERENCE",
                        "occurrences": [key, site.bolt],
                        "volume_mm3": overlap[0]["volume_mm3"],
                    }
                )
        head_seat = seating_area(bolt, posed[case.upper.occurrence], grip[1])
        if head_seat <= TOL:
            issues.append(
                {"code": "HEAD_SEATING", "occurrences": [site.bolt, case.upper.occurrence]}
            )
        engagement = None
        if threads := designation.threads:
            nut = posed[site.nut]
            box = extents(nut)
            nut_bore = centered(
                full_cylinders(nut),
                axis,
                internal=True,
                maximum_offset=match_window,
                spans=[box[2], box[5]],
            )
            raw_overlap = max(
                0, min(bolt_box[2] + threads.thread_from_tip_mm, box[5]) - max(bolt_box[2], box[2])
            )
            usable = max(0, raw_overlap - threads.axial_allowance_mm)
            nut_seat = seating_area(posed[case.lower.occurrence], nut, grip[0])
            engagement = {
                "nut": site.nut,
                "nominal_overlap_mm": raw_overlap,
                "engagement_mm": usable,
                "required_mm": threads.minimum_engagement_mm,
                "seat_area_mm2": nut_seat,
                "basis": "declared thread interval and CAD nut envelope",
            }
            # The thread envelope models engagement and seating. Fit class and helix geometry are supplied separately.
            if (
                not nut_bore
                or nut_seat <= TOL
                or math.dist(axis, nut_bore["xy_mm"]) > TOL
                or abs(box[5] - grip[0]) > TOL
                or usable + TOL < threads.minimum_engagement_mm
            ):
                issues.append(
                    {
                        "code": "THREAD_ENGAGEMENT",
                        "occurrences": [site.bolt, site.nut],
                        "actual_mm": usable,
                        "required_mm": threads.minimum_engagement_mm,
                    }
                )
        blockers = None
        if tool := case.head_tool:
            envelope = cq.Solid.makeCylinder(tool.radius_mm, tool.height_mm, (*axis, grip[1]))
            blockers = tool_blockers(envelope, posed, site.bolt)
            if blockers:
                issues.append(
                    {
                        "code": "HEAD_TOOL_ACCESS",
                        "occurrences": [site.bolt, *(b["occurrence"] for b in blockers)],
                    }
                )
            if bolt_box[5] > grip[1] + tool.height_mm + TOL:
                issues.append({"code": "HEAD_TOOL_REACH", "occurrences": [site.bolt]})
            elif bolt_box[5] > grip[1] + TOL:
                region = cq.Solid.makeBox(
                    bolt_box[3] - bolt_box[0] + 2,
                    bolt_box[4] - bolt_box[1] + 2,
                    bolt_box[5] - grip[1] + 1,
                    (bolt_box[0] - 1, bolt_box[1] - 1, grip[1]),
                )
                if bolt.intersect(region).cut(envelope).Volume() > 1e-6:
                    issues.append({"code": "HEAD_TOOL_ENVELOPE", "occurrences": [site.bolt]})
        data.append(
            {
                "id": site.id,
                "bolt": site.bolt,
                "axis_mm": list(axis),
                "shank": shank,
                "members": fit,
                "head_seat_area_mm2": head_seat,
                "threads": engagement,
                "head_tool_blockers": blockers,
                "issues": issues,
            }
        )
    issues = (
        []
        if seats
        else [{"code": "PLATE_INTERFACE", "occurrences": [m.occurrence for m in members]}]
    )
    complete = seats and all(
        site["shank"] is not None and len(site["members"]) == 2 for site in data
    )
    return {
        "site_count": len(data),
        "grip_mm": grip[1] - grip[0],
        "interface_area_mm2": interface_area,
        "sites": data,
        "issues": issues,
        "complete": complete,
        "passed": complete and not issues and not any(site["issues"] for site in data),
    }
