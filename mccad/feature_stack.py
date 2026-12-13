"""Evaluate feature stacks using exact solids and guarded semantic references."""

import math

import cadquery as cq

TOL = 1e-6


def close(left, right):
    return math.isclose(left, right, abs_tol=TOL, rel_tol=0)


def solid(shape, name):
    bodies = shape.Solids()
    if len(bodies) != 1 or not shape.isValid() or bodies[0].Volume() <= 0:
        raise ValueError(f"EXPECTED_ONE_VALID_SOLID: {name}")
    return bodies[0]


def cut(stock, tool, name):
    result = stock.cut(tool).clean()
    if result.Volume() >= stock.Volume() - 1e-9:
        raise ValueError(f"EMPTY_CUT: {name}")
    return result


def top_face(body):
    top = body.BoundingBox().zmax
    faces = [
        face
        for face in body.Faces()
        if face.geomType() == "PLANE"
        and close(face.Center().z, top)
        and close(face.normalAt().z, 1)
    ]
    if len(faces) != 1:
        raise ValueError("TOP_REFERENCE_AMBIGUOUS: require one horizontal face at the highest Z")
    return faces[0], top


def corner_edges(body):
    bounds = body.BoundingBox()
    corners = [(x, y) for x in (bounds.xmin, bounds.xmax) for y in (bounds.ymin, bounds.ymax)]
    vertical = [
        edge
        for edge in body.Edges()
        if edge.geomType() == "LINE"
        and close(edge.startPoint().x, edge.endPoint().x)
        and close(edge.startPoint().y, edge.endPoint().y)
        and close(edge.Length(), bounds.zlen)
        and close(edge.Center().z, (bounds.zmin + bounds.zmax) / 2)
    ]
    result = []
    for x, y in corners:
        matches = [
            edge for edge in vertical if close(edge.Center().x, x) and close(edge.Center().y, y)
        ]
        if len(matches) != 1:
            raise ValueError("CORNER_REFERENCE_AMBIGUOUS: require four full-height corner edges")
        result.extend(matches)
    return result


def drill(body, reference, operation):
    datum_face, datum_z = top_face(reference)
    face, top = top_face(body)
    if not close(datum_z, top):
        raise ValueError("TOP_REFERENCE_MOVED: choose the step that establishes the current top")
    diameter = operation["diameter"]
    seat = operation.get("counterbore")
    envelope = seat["diameter"] if seat else diameter
    bounds = body.BoundingBox()
    depth = operation.get("depth", bounds.zlen + 1)
    if seat and seat["depth"] >= bounds.zlen - TOL:
        raise ValueError("COUNTERBORE_DEPTH: the seat must be shallower than the stock")
    if "depth" in operation and depth >= bounds.zlen - TOL:
        raise ValueError("BLIND_HOLE_DEPTH: choose a shallower depth or a through drill")
    pattern = operation.get("pattern", {"count": [1, 1], "pitch": [0, 0]})
    nx, ny = pattern["count"]
    dx, dy = pattern["pitch"]
    x0, y0 = operation["center"]
    positions = [(x0 + i * dx, y0 + j * dy) for i in range(nx) for j in range(ny)]

    def cylinder(x, y, size, below):
        return cq.Solid.makeCylinder(size / 2, below + 1, (x, y, top + 1), (0, 0, -1))

    for x, y in positions:
        disk = cq.Face.makeFromWires(cq.Wire.makeCircle(envelope / 2, (x, y, top), (0, 0, 1)))
        if any(
            not close(surface.intersect(disk).Area(), disk.Area()) for surface in (datum_face, face)
        ):
            raise ValueError(f"HOLE_OUTSIDE_DATUM: bore at x={x:g}, y={y:g}")
        tool = cylinder(x, y, diameter, depth)
        if seat:
            # Unite the two coaxial tools before applying the cut.
            tool = tool.fuse(cylinder(x, y, seat["diameter"], seat["depth"])).clean()
        body = cut(body, tool, f"bore at x={x:g}, y={y:g}")
    return body, {"datum": operation["datum"], "top_z_mm": top, "centers_mm": positions}


def evaluate_stack(spec, shapes):
    body = shapes[spec["base"]]
    snapshots = {"base": body}
    evidence = []
    for step in spec["steps"]:
        key = step["id"]
        operation = step["operation"]
        kind = operation["kind"]
        report = {"id": key, "kind": kind}
        if step["suppressed"]:
            evidence.append(report | {"status": "suppressed"})
            continue
        before = body.Volume()
        details = {}
        try:
            match kind:
                case "cut":
                    body = cut(body, shapes[operation["tool"]], key)
                case "fuse":
                    body = body.fuse(shapes[operation["tool"]]).clean()
                case "drill":
                    body, details = drill(body, snapshots[operation["datum"]], operation)
                case "fillet":
                    body = body.fillet(operation["radius"], corner_edges(body))
                case "chamfer":
                    body = body.chamfer(operation["distance"], None, corner_edges(body))
            body = solid(body, key)
        except Exception as exc:
            # Errors from OCCT are surfaced as a failure of this named step.
            detail = str(exc).replace("\n", " ")[:300] or type(exc).__name__
            raise ValueError(f"FEATURE_STEP_FAILED: {key}: {detail}") from exc
        snapshots[key] = body
        evidence.append(
            report
            | details
            | {
                "status": "built",
                "volume_mm3": body.Volume(),
                "delta_volume_mm3": body.Volume() - before,
            }
        )
    return body, evidence
