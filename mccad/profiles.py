"""Compile independent sketch loops to named booleans with persistent wall checks."""

import math

from pydantic import Field

from .revisions import Custom, FeatureID, Length, ProfileRule, prepare
from .sketch import ProfileLoop, SketchSolve, solve
from .validation import Strict


class Opening(ProfileLoop):
    floor_mm: float = Field(
        default=0,
        ge=0,
        le=4999,
        multiple_of=0.001,
        description="Zero cuts through. Positive values leave a blind pocket floor.",
    )


class ProfileCompose(Strict):
    outer: ProfileLoop
    openings: dict[FeatureID, Opening] = Field(min_length=1, max_length=16)
    height_mm: float = Field(gt=0, le=4999, multiple_of=0.001)
    min_wall_mm: float = Field(gt=0, le=1000)
    density_kg_m3: float = Field(gt=0, le=30000)


def profile_compose(request: ProfileCompose) -> dict[str, object]:
    """Compose a multi-loop XY profile. Supply named circle, rectangle or line/arc path openings, optionally with floors. Preview the editable source to measure walls and reject thin or overlapping cuts."""
    features, drivers, cuts, through = {}, {}, {}, []
    stock = "outline"
    if set(request.openings) & ({"outline"} | {f"subtract_{i}" for i in range(16)}):
        raise ValueError("Reserved profile feature name")
    for key, loop in [("outline", request.outer), *request.openings.items()]:
        outer = key == "outline"
        z = 0 if outer else loop.floor_mm or -1
        height = round(request.height_mm - z + int(not outer), 3)
        if z >= request.height_mm:
            raise ValueError(f"{key} floor must be below the top of the stock")
        result = solve(
            SketchSolve(
                **loop.model_dump(exclude={"floor_mm"}),
                z=Length(value=z, unit="mm"),
                height=Length(value=height, unit="mm"),
            )
        )
        if result["status"] != "solved":
            return {"loop": key, **result}
        features[key] = result["feature"]
        if loop.driver:
            drivers[key] = loop.driver
        if not outer:
            cut = f"subtract_{len(cuts)}"
            features[cut] = {"op": "cut", "tool": key, "stock": stock}
            cuts[key] = stock = cut
            if z < 0:
                through.append(key)
    graph = {
        "version": "model.v1",
        "unit": "mm",
        "features": features,
        "parts": {"plate": {"body": stock, "density_kg_m3": request.density_kg_m3}},
        "occurrences": {"plate": {"part": "plate", "origin": [0, 0, 0]}},
    }
    rule = ProfileRule(outer="outline", cuts=cuts, through=through, min_wall_mm=request.min_wall_mm)
    source, _ = prepare(
        Custom(kind="custom.v1", graph=graph, sketch_drivers=drivers, profile_rules={"plate": rule})
    )
    return {
        "status": "compiled",
        "source": source.model_dump(),
        "next": "Use change_preview for solid validity, floor and wall distances. Compilation alone does not verify walls.",
    }


def check_rules(graph, rules):
    for part, rule in rules.items():
        features = graph["features"]
        body = graph["parts"].get(part, {}).get("body")
        pending = rule.cuts.copy()
        if not set(rule.through) <= pending.keys():
            raise ValueError("Unknown through opening")
        # Persistence can reorder dict keys. Follow the actual cut chain backwards.
        while pending:
            op = features.get(body, {})
            if op.get("op") != "cut" or pending.pop(op["tool"], None) != body:
                raise ValueError("Profile cut sequence changed or missing")
            body = op["stock"]
        if body != rule.outer or any(
            features[k]["op"] not in {"rectangle_extrude", "cylinder", "sketch_extrude", "extrude"}
            for k in [body, *rule.cuts]
        ):
            raise ValueError("Profile requires prismatic loops and the original stock")


def measure_walls(rules, solids):
    """In the CAD worker compare coplanar cap wires and faces, including curved edges."""

    def cap(body):
        faces = sorted(body.Faces(), key=lambda face: face.Center().z)
        lower = faces[0]
        z = lower.Center().z
        return lower.translate((0, 0, -z)), z, faces[-1].Center().z

    reports = {}
    for part, rule in rules.items():
        outline = rule["outer"]
        outside, bottom, top = cap(solids[outline])
        entries = {}
        rows = []

        def check(names, kind, gap, rows=rows, rule=rule):
            rows.append(
                {
                    "features": names,
                    "kind": kind,
                    "mm": round(gap, 6),
                    "passed": gap + 1e-7 >= rule["min_wall_mm"],
                }
            )

        for key in sorted(rule["cuts"]):
            inside, z, end = cap(solids[key])
            if end < top - 1e-7 or z >= top or (key in rule["through"] and z > bottom + 1e-7):
                raise ValueError("Opening depth does not match the profile")
            if key not in rule["through"]:
                check([key], "floor", z - bottom)
            contained = math.isclose(
                inside.intersect(outside).Area(), inside.Area(), rel_tol=1e-10, abs_tol=1e-7
            )
            check(
                [outline, key],
                "edge",
                outside.outerWire().distance(inside.outerWire()) if contained else 0,
            )
            for other, face in entries.items():
                check([other, key], "web", inside.distance(face))
            entries[key] = inside
        reports[part] = {
            "min_wall_mm": rule["min_wall_mm"],
            "passed": all(row["passed"] for row in rows),
            "limiting": min(rows, key=lambda row: row["mm"]),
            "checks": rows,
        }
    return reports
