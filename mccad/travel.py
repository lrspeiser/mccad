"""Headless travel analysis of one rigid group on a specific assembly revision."""

import json
import math
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .packages import generate, publish, save, verified_record
from .revisions import Materialize
from .validation import Strict

Name = Annotated[str, Field(pattern="^[a-z][a-z0-9_]{0,47}$")]
Dimension = Annotated[float, Field(ge=-5000, le=5000)]
Vector = Annotated[list[Dimension], Field(min_length=3, max_length=3)]


class Axis(Strict):
    axis: Vector = Field(description="Unit vector in the assembly coordinate system")

    @model_validator(mode="after")
    def unit(self):
        if abs(math.hypot(*self.axis) - 1) > 1e-10:
            raise ValueError("joint axis must be a unit vector")
        return self


class Hinge(Axis):
    kind: Literal["hinge"]
    pivot_mm: Vector
    travel_deg: float = Field(ge=-360, le=360)

    @property
    def end_si(self):
        return math.radians(self.travel_deg)


class Slide(Axis):
    kind: Literal["slide"]
    travel_mm: float = Field(ge=-3000, le=3000)

    @property
    def end_si(self):
        return self.travel_mm / 1000


class ForbiddenBox(Strict):
    name: Name
    origin_mm: Vector
    size_mm: list[Annotated[float, Field(gt=0.01, le=5000)]] = Field(min_length=3, max_length=3)


class Motion(Strict):
    joint: Annotated[Hinge | Slide, Field(discriminator="kind")]
    moving: list[Name] = Field(default_factory=list, max_length=64)
    frame: Name | None = None
    clearance_mm: float = Field(default=0.5, ge=0.01, le=100)
    duration_s: float = Field(default=1, ge=0.05, le=60)
    keepouts: list[ForbiddenBox] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def unique(self):
        if bool(self.frame) == bool(self.moving) or len(set(self.moving)) != len(self.moving):
            raise ValueError("supply one frame or a nonempty set of distinct occurrence IDs")
        if len({k.name for k in self.keepouts}) != len(self.keepouts):
            raise ValueError("duplicate obstacle")
        if abs(self.joint.end_si) < 1e-7:
            raise ValueError("nonzero joint travel required")
        return self

    def resolve(self, plan):
        model = plan["model"]
        occurrences = model["occurrences"]
        if self.frame:
            frames = model.get("frames", {})
            if self.frame not in frames:
                raise ValueError("unknown moving frame")

            def under(frame):
                while frame is not None:
                    if frame == self.frame:
                        return True
                    frame = frames[frame].get("parent")
                return False

            keys = [k for k, o in occurrences.items() if under(o.get("frame"))]
        else:
            keys = self.moving
        if not keys or set(keys) - set(occurrences):
            raise ValueError("unknown moving occurrence")
        return sorted(keys)


class Travel(Materialize):
    motion: Motion


def require_solver():
    if find_spec("mujoco") is None:
        raise RuntimeError("motion analysis requires uv sync --locked --extra motion")


def analyze(request: Travel):
    """Return a diagnostic package even if travel is blocked. Never move the ledger head."""
    require_solver()
    record = verified_record(request)
    moving = request.motion.resolve(record["plan"])
    with TemporaryDirectory(dir=outputs() / "v2") as tmp:
        root = Path(tmp)
        built = generate(root, record["source"], record["plan"], request.verify_spice)
        save(root, "motion-case.json", request.motion.model_dump())
        worker("travel_check", root)
        report = json.loads((root / "motion.json").read_text())
        if report["status"] != "clear":
            built["warnings"].append("MOTION_" + report["status"].upper())
        built["motion"] = {
            "status": report["status"],
            "moving": moving,
            "witness": report["witness"],
            "query_count": report["query_count"],
            "dynamics": report["dynamics"],
        }
        return publish(root, record, built)
