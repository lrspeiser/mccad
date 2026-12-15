"""Full-depth verification of an isolated rounded rectangular blind recess."""

import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .imported_bore import Center
from .validation import Strict

Side = Annotated[float, Field(gt=0.01, le=5000)]


class Recess(Strict):
    center_mm: Center = Field(
        description="Part-local coordinates along the other axes in XYZ order."
    )
    size_mm: list[Side] = Field(min_length=2, max_length=2)
    radius_mm: float = Field(default=0, ge=0, le=2500)
    depth_mm: Side

    @model_validator(mode="after")
    def radius(self):
        if 2 * self.radius_mm >= min(self.size_mm):
            raise ValueError("Corner radius must leave straight sides")
        return self


class Pocket(Recess):
    op: Literal["pocket"]
    target: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,200}$")
    face: Literal["+x", "-x", "+y", "-y", "+z", "-z"] = "+z"
    min_wall_mm: float = Field(default=1, gt=0.01, le=500)
    previous: Recess | None = Field(
        default=None,
        description="Complete previous recess on the same outer plane, including its corner fillets.",
    )


def cut_pocket(body, op):
    import cadquery as cq

    from .solids import extents

    if len(body.Solids()) != 1 or not body.isValid() or len(body.Faces()) > 512:
        raise ValueError("Pocket requires one valid solid with at most 512 faces")
    body = body.Solids()[0]
    bounds = extents(body)
    axis = "xyz".index(op.face[1])
    direction = 1 if op.face[0] == "+" else -1
    outer = bounds[axis + 3 if direction == 1 else axis]
    normal = [direction if i == axis else 0 for i in range(3)]
    xdir = (0, 1, 0) if axis == 0 else (1, 0, 0)

    def tool(spec, wall=0):
        center = spec.center_mm.copy()
        center.insert(axis, outer)
        plane = cq.Plane(tuple(center), xDir=xdir, normal=tuple(normal))
        stock = (
            cq.Workplane(plane)
            .rect(*(v + 2 * wall for v in spec.size_mm))
            .extrude(-spec.depth_mm - wall)
        )
        if radius := spec.radius_mm + wall:
            stock = stock.edges(cq.selectors.ParallelDirSelector(cq.Vector(*normal))).fillet(radius)
        shape = stock.val()
        w, h = spec.size_mm
        volume = ((w + 2 * wall) * (h + 2 * wall) - (4 - math.pi) * radius**2) * (
            spec.depth_mm + wall
        )
        return verify(shape, volume)

    def same(a, b):
        return math.isclose(a, b, abs_tol=1e-6, rel_tol=1e-11)

    def verify(shape, volume):
        if len(shape.Solids()) != 1 or not shape.isValid() or not same(shape.Volume(), volume):
            raise ValueError("Pocket solid or removed volume failed verification")
        return shape.Solids()[0]

    if prev := op.previous:
        fill = tool(prev)
        # Check a thin collar and the floor before filling. A larger missing
        # cavity, adjacent open slot or deeper cut cannot be mistaken for this one.
        collar = tool(prev, min(0.05, op.min_wall_mm))
        if not same(body.intersect(fill).Volume(), 0) or not same(
            body.intersect(collar).Volume(), collar.Volume() - fill.Volume()
        ):
            raise ValueError("Previous pocket must match the complete existing recess and floor")
        body = verify(body.fuse(fill).clean(), body.Volume() + fill.Volume())
    guard = tool(op, op.min_wall_mm)
    if not same(body.intersect(guard).Volume(), guard.Volume()):
        raise ValueError("Insufficient side wall, floor or stock for this pocket")
    cutter = tool(op)
    return verify(body.cut(cutter).clean(), body.Volume() - cutter.Volume())
