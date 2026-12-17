"""A small illustrative scene, independent of CAD, physical units and analysis."""

from typing import Annotated, Literal

from pydantic import Field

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
