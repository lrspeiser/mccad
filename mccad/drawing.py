"""Drive a revision from millimeter constraints. All previews use the native CAD compiler."""

import copy
import math

from pydantic import Field

from .assembly_edit import Handle
from .design_workflow import WorkflowProject
from .revisions import Read, Sha, Write, read
from .sketch_chat import Ink, _pin, reference
from .validation import Strict

AXES = ("width", "depth", "height")
PLANES = {"front": (0, 2), "side": (1, 2), "top": (0, 1)}
FORMS = {"extrude": (0, 1, 2, "z"), "extrude_xz": (0, 2, 1, "y"), "extrude_yz": (1, 2, 0, "x")}


class DrawingRef(WorkflowProject):
    include_png: bool = False
    base: Sha | None = None
    viewed_run: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class DrawingEdit(Strict):
    feature: str = Field(default="", max_length=120)
    values: dict[str, float] = Field(min_length=1, max_length=32)
    sketch: Handle | None = None


class DrawingRequest(DrawingRef):
    edit: DrawingEdit


def source_for(ctx):
    _pin(ctx)
    if ctx.viewed_run:
        from .design_review import project
        from .project_parts import json_file, stored_result

        root, m = stored_result(ctx.viewed_run)
        base = m.get("base") if m.get("status") == "preview" else m.get("revision")
        if (
            project(root, m) != (ctx.project, ctx.branch)
            or base != ctx.base
            or m.get("iteration_phase")
        ):
            raise ValueError("Reopen a model or final preview in the current project and revision")
        return json_file(root, m, "source.json", {}), json_file(root, m, "command.json", {}).get(
            "metadata"
        )
    if ctx.base:
        design = read(Read(project=ctx.project, branch=ctx.branch, revision=ctx.base))
        return design["source"], None
    return {}, None


def dimensions(source):
    if source.get("kind") == "enclosure.v1":
        return {"enclosure": {k: source[k + "_mm"] for k in AXES if k + "_mm" in source}}
    if source.get("swerve"):
        return {}
    result = {}
    for name, f in source.get("graph", {}).get("features", {}).items():
        op = f["op"]
        if name.startswith("board_mask_"):
            continue
        if op == "rectangle_extrude":
            result[name] = dict(zip(AXES, [*f["size"], f["height"]], strict=True))
        elif op == "cylinder":
            result[name] = {"diameter": 2 * f["radius"]}
            if not any(
                a.get("op") == "cut" and a["tool"] == name
                for a in source["graph"]["features"].values()
            ):
                result[name]["height"] = f["height"]
        elif op in FORMS:
            a, b, c, _ = FORMS[op]
            result[name] = {
                AXES[j]: max(row[i] for row in f["profile"]) - min(row[i] for row in f["profile"])
                for i, j in enumerate((a, b))
            }
            result[name][AXES[c]] = f["height"]
        elif op == "sketch_extrude" and name not in source.get("sketch_drivers", {}):
            fields = {
                k: v["value"]
                for k, v in f["path"]["constraints"].items()
                if v["kind"] in {"x", "y", "dx", "dy"}
            }
            if fields:
                result[name] = fields
    return result


def drawing_inspect(request: DrawingRef) -> dict[str, object]:
    """Read named editable feature dimensions in millimeters, pinned to a revision or preview."""
    source, _ = source_for(request)
    visuals = {}
    if getattr(request, "include_png", False):
        if not request.viewed_run:
            raise ValueError("Pass viewed_run to project the displayed STEP")
        from .project_parts import stored_result
        from .step_board import native_views

        visuals = native_views(*stored_result(request.viewed_run))
    return {
        **visuals,
        "features": dimensions(source),
        "unit": "mm",
        "views": {k: [AXES[i] for i in pair] for k, pair in PLANES.items()},
    }


def mm(x):
    return round(float(x), 3)


def loop(points):
    import cv2
    import numpy as np

    if len(points) < 3 or math.dist(points[0], points[-1]) > 15:
        raise ValueError(
            "Close the outline before using dimensions, or use Generate CAD for rough strokes"
        )
    path = cv2.approxPolyDP(np.array(points, dtype=np.float32), 1.5, True)
    if len(path) < 3 or len(path) > 120 or abs(cv2.contourArea(path)) < 16:
        raise ValueError("Use one simple closed outline per view")
    return path.reshape(-1, 2).tolist()


def profiles(data):
    """Each view defines at most one perimeter. Top circles are independent through cuts."""
    result = {}
    openings = []
    for face in PLANES:
        marks = [
            Ink.model_validate(s)
            for s in data["strokes"]
            if s.get("view") == face and s["tool"] not in ("text", "arrow")
        ]
        chain = []
        for s in marks:
            if s.tool == "oval" and face == "top" and (face in result or chain):
                openings.append(s.points)
                continue
            if face in result:
                raise ValueError(
                    "Use one outline per view and add circular openings in Top after its perimeter"
                )
            if s.tool in ("line", "pen"):
                if chain:
                    if math.dist(chain[-1], s.points[-1]) < math.dist(chain[-1], s.points[0]):
                        s.points.reverse()
                    if math.dist(chain[-1], s.points[0]) > 15:
                        raise ValueError("Join successive lines end to end")
                    chain.extend(s.points[1:])
                else:
                    chain = list(s.points)
            elif chain:
                raise ValueError("Finish the connected outline first")
            else:
                from .sketch_chat import _shape

                result[face] = (s.tool, _shape(s)[:-1])
        if chain:
            result[face] = ("pen", loop(chain))
    if not result:
        raise ValueError("Draw a closed perimeter in Front, Side or Top first")
    return result, openings


def new_source(ctx, edit, values):
    if ctx.base or ctx.viewed_run or edit.feature:
        raise ValueError("Start a new design to constrain a blank board")
    data, _ = reference(ctx.model_copy(update={"sketch": edit.sketch}))
    if data["viewed_run"] or not data["strokes"][0].get("view"):
        raise ValueError("Use a blank linked whiteboard")
    if not set(AXES) <= values.keys() or set(values) - {*AXES, "diameter"}:
        raise ValueError("Enter width, depth and height in millimeters")
    profiles_by_face, holes = profiles(data)
    if "diameter" in values and len(holes) != 1:
        raise ValueError("Draw one top opening to supply its diameter")
    bounds = [values[k] for k in AXES]
    features = {
        "board_stock": {
            "op": "rectangle_extrude",
            "origin": [0, 0, 0],
            "size": bounds[:2],
            "height": bounds[2],
        }
    }
    body = "board_stock"
    for face, (tool, points) in profiles_by_face.items():
        a, b = PLANES[face]
        c = 3 - a - b
        left, top = map(min, zip(*points, strict=True))
        right, bottom = map(max, zip(*points, strict=True))
        if left == right or top == bottom:
            raise ValueError("The profile needs area")

        def convert(x, y, left=left, right=right, bottom=bottom, top=top, a=a, b=b):
            return [
                mm(bounds[a] * (x - left) / (right - left)),
                mm(bounds[b] * (bottom - y) / (bottom - top)),
            ]

        if tool != "box":
            op, axis = {
                "front": ("extrude_xz", "y"),
                "side": ("extrude_yz", "x"),
                "top": ("extrude", "z"),
            }[face]
            key = "board_mask_" + face
            features[key] = {
                "op": op,
                "profile": [convert(x, y) for x, y in points],
                axis: -1,
                "height": bounds[c] + 2,
            }
            next_body = "board_shape_" + face
            features[next_body] = {"op": "intersect", "left": body, "right": key}
            body = next_body
        if face == "top":
            for i, ((x, y), (u, v)) in enumerate(holes):
                p, q = convert(x, y), convert(u, v)
                center = [mm((r + s) / 2) for r, s in zip(p, q, strict=True)]
                for j in range(2):
                    if abs(center[j] - bounds[j] / 2) < bounds[j] * 0.012:
                        center[j] = bounds[j] / 2
                diameter = values.get("diameter", mm((abs(p[0] - q[0]) + abs(p[1] - q[1])) / 2))
                key = f"board_hole_{i + 1}"
                features[key] = {
                    "op": "cylinder",
                    "origin": [*center, -1],
                    "height": bounds[2] + 2,
                    "radius": diameter / 2,
                }
                cut = f"board_cut_{i + 1}"
                features[cut] = {"op": "cut", "stock": body, "tool": key}
                body = cut
    check_holes(features)
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": features,
            "parts": {"part": {"body": body, "density_kg_m3": 1000}},
            "occurrences": {"part": {"part": "part", "origin": [0, 0, 0]}},
        },
    }


def check_holes(features):
    stock = features.get("board_stock")
    if not stock or stock.get("op") != "rectangle_extrude":
        return
    holes = []
    for name, f in features.items():
        if not name.startswith("board_hole_") or f["op"] != "cylinder":
            continue
        x, y = f["origin"][:2]
        r = f["radius"]
        if r <= 0 or min(x, y, stock["size"][0] - x, stock["size"][1] - y) <= r:
            raise ValueError(
                "The opening crosses the stock edge. Reduce its diameter or enlarge the stock."
            )
        if any(math.dist((x, y), p) <= r + s for p, s in holes):
            raise ValueError("Two openings overlap")
        if "board_mask_top" in features:
            import cv2
            import numpy as np

            ring = np.asarray(features["board_mask_top"]["profile"], dtype=np.float32)
            if cv2.pointPolygonTest(ring, (x, y), True) <= r:
                raise ValueError("The through-hole crosses the top perimeter")
        holes.append(((x, y), r))


def resize_profile(f, ratios):
    a, b, c, _ = FORMS[f["op"]]
    corner = list(map(min, zip(*f["profile"], strict=True)))
    for row in f["profile"]:
        for i, j in enumerate((a, b)):
            row[i] = mm(corner[i] + (row[i] - corner[i]) * ratios[j])
    return c


def change(source, feature, values):
    from .sketch import set_dimension

    fields = dimensions(source).get(feature, {})
    if not values or set(values) - fields.keys():
        raise ValueError("Choose a named driving dimension from drawing_inspect")
    if source["kind"] == "enclosure.v1":
        for key, v in values.items():
            source[key + "_mm"] = v
        return
    features = source["graph"]["features"]
    f = features[feature]
    if f["op"] == "sketch_extrude":
        for key, v in values.items():
            set_dimension(f, key, v)
        return
    if min(values.values()) <= 0:
        raise ValueError("Lengths must be positive")
    if f["op"] == "cylinder":
        if "diameter" in values:
            f["radius"] = values["diameter"] / 2
        if "height" in values:
            f["height"] = values["height"]
    else:
        old = [fields[k] for k in AXES]
        size = [values.get(k, fields[k]) for k in AXES]
        ratios = [y / x for x, y in zip(old, size, strict=True)]
        if f["op"] == "rectangle_extrude":
            f.update(size=size[:2], height=size[2])
            x, y, z = f["origin"]
            for name, g in features.items():
                if feature == "board_stock" and name.startswith("board_mask_") and g["op"] in FORMS:
                    g["height"] = size[resize_profile(g, ratios)] + 2
                if g["op"] != "cylinder" or not any(
                    t["op"] == "cut"
                    and t["tool"] == name
                    and (
                        t["stock"] == feature
                        or (feature == "board_stock" and name.startswith("board_hole_"))
                    )
                    for t in features.values()
                ):
                    continue
                for i, origin in enumerate((x, y)):
                    if math.isclose(g["origin"][i] - origin, old[i] / 2, abs_tol=0.0005):
                        g["origin"][i] = origin + size[i] / 2
                if g["origin"][2] <= z and g["origin"][2] + g["height"] >= z + old[2]:
                    g["height"] = mm(g["height"] + size[2] - old[2])
        else:
            f["height"] = size[resize_profile(f, ratios)]
    check_holes(features)


def command(ctx, edit):
    from uuid import uuid4

    values = {k: mm(v) for k, v in edit.values.items()}
    if any(abs(x) > 100000 or abs(x - values[k]) > 1e-7 for k, x in edit.values.items()):
        raise ValueError("Use millimeter values on a 0.001 mm grid")
    metadata = None
    if edit.sketch:
        if min(values.values()) <= 0:
            raise ValueError("Use positive dimensions")
        source = new_source(ctx, edit, values)
    else:
        original, metadata = source_for(ctx)
        source = copy.deepcopy(original)
        change(source, edit.feature, values)
    return Write(
        project=ctx.project,
        branch=ctx.branch,
        base=ctx.base,
        key=uuid4().hex,
        source=source,
        metadata=metadata,
    )


def drawing_preview(request: DrawingRequest) -> dict[str, object]:
    """Constrain a sketch using width, depth, height and optional top hole diameter, or edit a feature from drawing_inspect. Millimeters. Review before change_commit."""
    from .change import preview

    req = command(request, request.edit)
    result = preview(req)
    if request.include_png:
        from .project_parts import stored_result
        from .step_board import native_views

        result.update(native_views(*stored_result(result["run"])))
    return result | {"features": dimensions(req.source.model_dump())}
