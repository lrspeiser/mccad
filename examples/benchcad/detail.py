"""Optional section details. Locations live in private reviewer notes, never in model input."""

from pathlib import Path

import cadquery as cq
from section import section


def detail(case, spec):
    """Cut corresponding STEP files in their native frames using a common window size."""
    width, height = spec["window"]
    result = {
        "title": spec["title"],
        "subtitle": spec["subtitle"],
        "width": width,
        "height": height,
        "views": [],
    }
    arms = ["reference", "stock", "outpace"]
    if "alternative" in spec:
        arms.append("alternative")
    for arm in arms:
        frame = spec[arm]
        path = (
            Path("public/task1/cases") / case.name[3:] / "gt/gt.step"
            if arm == "reference"
            else case / arm / "evaluation/model.step"
        )
        if arm == "alternative":
            path = Path("alternative/option.step")
        x, y = cq.Vector(*frame["right"]).normalized(), cq.Vector(*frame["down"]).normalized()
        assert abs(x.dot(y)) < 1e-8
        o = cq.Vector(*frame["start"])
        corners = [
            o + x * dx + y * dy
            for dx, dy in [
                (-width / 2, 0),
                (width / 2, 0),
                (width / 2, height),
                (-width / 2, height),
            ]
        ]
        region = cq.Face.makeFromWires(cq.Wire.makePolygon(corners, close=True))
        body = cq.importers.importStep(str(path)).val()
        cut = region.intersect(body)
        paths = []
        for face in cut.Faces():
            v, f = face.tessellate(0.001, 0.05)
            pts = [(round((p - o).dot(x) + width / 2, 5), round((p - o).dot(y), 5)) for p in v]
            for tri in f:
                paths.append("M" + "L".join(f"{pts[i][0]},{pts[i][1]}" for i in tri) + "Z")
        spans = section(path, o.toTuple(), y.toTuple(), height)
        result["views"].append({"arm": arm, "path": "".join(paths), "spans": spans})
    return result
