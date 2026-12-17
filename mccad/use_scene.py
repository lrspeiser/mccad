"""A small illustrative scene, independent of CAD, physical units and analysis."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .validation import Strict

Vector = Annotated[
    list[Annotated[float, Field(ge=-100, le=100)]], Field(min_length=3, max_length=3)
]


class ScenePart(Strict):
    shape: Literal["box", "cylinder", "ring", "sphere", "capsule", "wheel"]
    center: Vector
    size: list[Annotated[float, Field(gt=0, le=160)]] = Field(
        min_length=3, max_length=3, description="Overall width, height, depth before rotation."
    )
    finish: Literal["steel", "rubber", "ceramic", "wood", "context", "contact", "moving"]
    rotation: list[Annotated[float, Field(ge=-360, le=360)]] | None = Field(
        default=None,
        min_length=3,
        max_length=3,
        exclude_if=lambda v: v is None,
        description="Optional XYZ Euler angles in degrees. Cylinder, wheel, ring and capsule axes start vertical.",
    )


class MotionPhase(Strict):
    at: int = Field(ge=0, le=99, description="Start as a percentage of the cycle.")
    title: str = Field(min_length=1, max_length=22)
    action: str = Field(min_length=1, max_length=105)


class MotionMove(Strict):
    """One relative slide or rotation. Group related parts by zero-based index."""

    parts: list[Annotated[int, Field(ge=0, le=23)]] = Field(min_length=1, max_length=24)
    start: int = Field(ge=0, le=99)
    end: int = Field(ge=1, le=100)
    travel: Vector | None = Field(default=None, exclude_if=lambda v: v is None)
    pivot: Vector | None = Field(default=None, exclude_if=lambda v: v is None)
    axis: Literal["x", "y", "z"] | None = Field(default=None, exclude_if=lambda v: v is None)
    degrees: float = Field(default=0, ge=-3600, le=3600)

    @model_validator(mode="after")
    def meaningful(self):
        if self.end <= self.start or len(set(self.parts)) != len(self.parts):
            raise ValueError("Use distinct part indices and increasing start and end percentages")
        if bool(self.degrees) != bool(self.axis) or (self.pivot and not self.axis):
            raise ValueError("Supply an axis and nonzero degrees together for rotation")
        if not self.axis and not any(self.travel or []):
            raise ValueError("Show a nonzero displacement or rotation")
        return self


class MotionSequence(Strict):
    phases: list[MotionPhase] = Field(min_length=2, max_length=6)
    moves: list[MotionMove] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def ordered(self):
        starts = [phase.at for phase in self.phases]
        if starts[0] != 0 or starts != sorted(set(starts)):
            raise ValueError("Start the first phase at zero and order subsequent phases by time")
        return self


class UseScene(Strict):
    """Illustrate a use assumption or mechanism. Never use these proportions for measurement."""

    caption: str = Field(min_length=1, max_length=108)
    parts: list[ScenePart] = Field(min_length=2, max_length=24)
    motion: list[Vector] | None = Field(
        default=None,
        min_length=2,
        max_length=2,
        exclude_if=lambda v: v is None,
        description="Start and end of one motion arrow in scene coordinates.",
    )

    sequence: MotionSequence | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def bind_parts(self):
        if self.sequence and any(max(m.parts) >= len(self.parts) for m in self.sequence.moves):
            raise ValueError("Move only zero-based part indices present in this view")
        return self


MOTION_GUIDE = (
    " For each moving concept include diagram.view.sequence, with the parts at the initial "
    "pose. Show a complete use cycle. Use 2–6 short phases starting at 0 percent, naming "
    "what happens and where the contact occurs. Align comparable phase starts across both "
    "concepts. Give moves with start and end percentages, zero-based indices into this "
    "view's parts, relative travel or a world axis and degrees about a shared pivot "
    "(default each part's own center). Later moves build on earlier ones. Keep connected "
    "pieces together. Leave out sequence for static objects. Never invent physical results."
)

SCENE_GUIDE = (
    " Draw a close-up of a real moment in use. Show recognizable silhouettes, surrounding "
    "objects and how surfaces actually meet. Show the assumption or tradeoff at the contact, "
    "clearance or path that matters. Compose 3D views using 6–18 simple parts in arbitrary "
    "visual units. Use [x,y,z], x right, y up, z toward the viewer, viewed from slightly above "
    "and right. Keep subject centered within about 100 units wide. Use natural finishes, context "
    "for surroundings, contact for the critical interface and moving for the active part. "
    "Include a motion arrow if useful. Keep camera, scale, support and workpiece identical "
    "across alternatives. Change the geometry that explains the difference. Caption the specific "
    "assumption or action in plain words. No invented measurements, abstract symbol charts or "
    "claims of tested fit, working motion or simulation. These are illustrative views only. "
)
