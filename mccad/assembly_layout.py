"""Store explicit joints and keep-outs beside STEP geometry."""

from math import hypot
from typing import Literal

from pydantic import Field, model_validator

from .assembly_edit import (
    AssemblyEdit,
    Digest,
    Instance,
    Vector,
    build_revision,
    installed,
    selected,
)
from .broadphase import candidates
from .packages import save
from .qualification import publish
from .validation import Strict


class Joint(Strict):
    name: Instance
    moving: Instance
    kind: Literal["revolute", "slider"]
    axis: Vector
    origin_mm: Vector
    minimum: float
    maximum: float
    evidence: Literal["measured", "documented", "assumed"]

    @model_validator(mode="after")
    def usable(self):
        if self.minimum >= self.maximum or hypot(*self.axis) <= 1e-9:
            raise ValueError("require an ordered joint range and nonzero axis")
        if self.kind == "revolute" and not -360 <= self.minimum < self.maximum <= 360:
            raise ValueError("revolute range must be within one revolution")
        return self


class Keepout(Strict):
    name: Instance
    minimum_mm: Vector
    maximum_mm: Vector

    @model_validator(mode="after")
    def positive_extent(self):
        if any(a >= b for a, b in zip(self.minimum_mm, self.maximum_mm, strict=True)):
            raise ValueError("keep-out bounds must have positive extent")
        return self


class AssemblyLayout(Strict):
    source: Digest
    joints: list[Joint] = Field(max_length=30)
    keepouts: list[Keepout] = Field(max_length=30)
    samples: int = Field(default=5, ge=2, le=12)


def layout(request):
    tree = installed(request.source)
    names = [row.name for row in request.joints] + [row.name for row in request.keepouts]
    if len(set(names)) != len(names):
        raise ValueError("joint and keep-out names must be unique")

    def build(root):
        checks = []
        for joint in request.joints:
            selected(tree, joint.moving)
            axis_size = hypot(*joint.axis)
            for i in range(request.samples):
                position = joint.minimum + (joint.maximum - joint.minimum) * i / (
                    request.samples - 1
                )
                pose = (
                    {
                        "axis": joint.axis,
                        "pivot_mm": joint.origin_mm,
                        "angle_deg": position,
                    }
                    if joint.kind == "revolute"
                    else {
                        "translation_mm": [
                            coordinate * position / axis_size for coordinate in joint.axis
                        ]
                    }
                )
                preview = build_revision(
                    AssemblyEdit.model_validate(
                        {
                            "source": request.source,
                            "operations": [{"op": "move", "target": joint.moving, "pose": pose}],
                        }
                    )
                )
                checks.append(
                    {
                        "joint": joint.name,
                        "position": position,
                        "evidence": joint.evidence,
                        "fit": preview["summary"]["fit"],
                        "keepout_candidates": overlaps(tree, joint, pose, request.keepouts),
                    }
                )
        result = {
            "source": request.source,
            "joints": len(request.joints),
            "keepouts": len(request.keepouts),
            "poses": len(checks),
            "basis": "Explicit external joint records. STEP assembly placement alone does not establish native mates or hard stops. Sampled poses omit motion between samples.",
        }
        save(root, "layout.json", request.model_dump(mode="json"))
        save(root, "layout-checks.json", result | {"checks": checks})
        return result

    return publish("assembly-layout", build)


def overlaps(tree, joint, pose, keepouts):
    import cadquery as cq

    from .assembly_edit import Pose
    from .exchange import placement
    from .imports import home
    from .solids import extents

    if not keepouts:
        return []
    rows = selected(tree, joint.moving)
    moving = []
    delta = Pose.model_validate(pose).location()
    definitions = tree["definitions"]
    loaded = {}
    for row in rows:
        ref = row["ref"]
        if ref not in loaded:
            meta = definitions[ref]
            loaded[ref] = cq.Shape.importBin(
                str(home(meta["source"]) / "library" / (meta["library_ref"] + ".bin"))
            )
        moving.append(extents(loaded[ref].moved(delta * placement(row["matrix"]))))
    masks = candidates(moving, [k.minimum_mm + k.maximum_mm for k in keepouts])
    return [
        {"occurrence": row["id"], "keepout": k.name}
        for row, column in zip(rows, masks, strict=True)
        for k, hit in zip(keepouts, column, strict=True)
        if hit
    ]
