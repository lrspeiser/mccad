"""Restricted feature edits on single imported prismatic solids, in local coordinates."""

import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field

from .imports import home, install
from .packages import sha
from .validation import Strict

Center = Annotated[
    list[Annotated[float, Field(ge=-100000, le=100000)]], Field(min_length=2, max_length=2)
]


class Hole(Strict):
    center_mm: Center = Field(
        description="Local coordinates in the two remaining axes in XYZ order, e.g. X,Y for a Z bore."
    )
    diameter_mm: float = Field(gt=0.01, le=2000)


class Bore(Hole):
    op: Literal["bore"]
    target: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,200}$")
    axis: Literal["x", "y", "z"] = "z"
    previous: Hole | None = Field(
        default=None,
        description="To move or resize, identify one complete existing through-hole. Omit to drill a new one.",
    )
    min_wall_mm: float = Field(default=1, gt=0.01, le=500)


def machine(body, op):
    import cadquery as cq

    from .solids import extents

    if len(body.Solids()) != 1 or not body.isValid() or len(body.Faces()) > 512:
        raise ValueError("Bore requires one valid solid with at most 512 faces")
    body = body.Solids()[0]
    i = "xyz".index(op.axis)
    bounds = extents(body)
    height = bounds[i + 3] - bounds[i]
    direction = [int(k == i) for k in range(3)]

    def cylinder(spec, margin=0, extra=0):
        xyz = spec.center_mm.copy()
        xyz.insert(i, bounds[i] - extra)
        return cq.Solid.makeCylinder(
            spec.diameter_mm / 2 + margin, height + 2 * extra, tuple(xyz), tuple(direction)
        )

    def verify(shape, volume):
        if (
            len(shape.Solids()) != 1
            or not shape.isValid()
            or not math.isclose(shape.Volume(), volume, rel_tol=1e-10, abs_tol=1e-5)
        ):
            raise ValueError("Through-bore operation failed solid or volume verification")
        return shape.Solids()[0]

    if prev := op.previous:
        faces = []
        for f in body.Faces():
            if f.geomType() != "CYLINDER":
                continue
            c = f._geomAdaptor().Cylinder()
            pos = list(c.Location().Coord())
            pos.pop(i)
            if (
                abs(abs(c.Axis().Direction().Coord()[i]) - 1) < 1e-10
                and math.dist(pos, prev.center_mm) < 1e-6
                and abs(2 * c.Radius() - prev.diameter_mm) < 1e-6
            ):
                faces.append(f)
        if not math.isclose(
            sum(f.Area() for f in faces),
            math.pi * prev.diameter_mm * height,
            abs_tol=1e-6,
            rel_tol=1e-8,
        ):
            raise ValueError("Previous bore must match an entire straight through-hole")
        fill = cylinder(prev)
        body = verify(body.fuse(fill).clean(), body.Volume() + fill.Volume())
    wall = cylinder(op, op.min_wall_mm)
    if not math.isclose(body.intersect(wall).Volume(), wall.Volume(), abs_tol=1e-6, rel_tol=1e-9):
        raise ValueError(
            "Insufficient material or through-depth for the bore and requested minimum wall"
        )
    return verify(body.cut(cylinder(op, extra=1)).clean(), body.Volume() - cylinder(op).Volume())


def apply_cut(tree, rows, shape, op, operation):
    import cadquery as cq

    if len(rows) != 1 or rows[0]["id"] != op.target:
        raise ValueError("Select exactly one leaf occurrence for the cut")
    row = rows[0]
    old = tree["definitions"][row["ref"]]
    if old.get("face_rgba"):
        raise ValueError("Cut on per-face finishes requires an explicit finish remap")
    body = operation(shape(row["ref"]), op)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "cut.brep"
        if not body.exportBrep(str(path)):
            raise ValueError("Failed to persist cut geometry")
        source = install(path, publish_review=False)
    library = home(source) / "library"
    definitions = json.loads((library / "tree.json").read_text())["definitions"]
    if len(definitions) != 1:
        raise ValueError("Unexpected number of cut bodies")
    ref, meta = next(iter(definitions.items()))
    persisted = library / f"{ref}.bin"
    check = cq.Shape.importBin(str(persisted))
    if (
        not meta["triangles"]
        or not check.isValid()
        or len(check.Solids()) != 1
        or not math.isclose(check.Volume(), body.Volume(), abs_tol=1e-5)
    ):
        raise ValueError("Cut did not survive readback")
    key = source + ":" + ref
    tree["definitions"][key] = meta | {
        "source": source,
        "library_ref": ref,
        "library_sha256": sha(persisted),
        "mesh_sha256": sha(library / f"{ref}.npz"),
        "rgba": old.get("rgba"),
    }
    row["ref"] = key
    row.pop("bounds", None)
