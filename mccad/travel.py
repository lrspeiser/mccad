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


class Mate(Strict):
    first: Name
    second: Name
    normal: Literal["x", "y", "z", "coaxial", "linear_bearing"]
    min_gap_mm: float = Field(default=0, ge=0, le=1)
    max_gap_mm: float = Field(default=0.001, ge=0, le=1)


class Motion(Strict):
    secondary_frame: Name | None = None
    extra_travel_mm: float = Field(default=0, ge=-3000, le=3000)
    contacts: list[Mate] = Field(default_factory=list, max_length=80)
    query_budget: int = Field(default=4096, ge=3, le=65536)

    joint: Annotated[Hinge | Slide, Field(discriminator="kind")]
    moving: list[Name] = Field(default_factory=list, max_length=1024)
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
        if (self.secondary_frame or self.extra_travel_mm) and not (
            self.frame
            and self.secondary_frame
            and self.secondary_frame != self.frame
            and self.extra_travel_mm
            and isinstance(self.joint, Slide)
        ):
            raise ValueError("Coupled translation needs a distinct nested frame and extra travel")
        pairs = {frozenset((m.first, m.second)) for m in self.contacts}
        if len(pairs) != len(self.contacts) or any(len(k) != 2 for k in pairs):
            raise ValueError("Use unique pairs of distinct mating parts")
        if abs(self.joint.end_si) < 1e-7:
            raise ValueError("nonzero joint travel required")
        return self

    def secondary(self, plan):
        if not self.secondary_frame:
            return set()
        nested = set(self.model_copy(update={"frame": self.secondary_frame}).resolve(plan))
        if not nested < set(self.resolve(plan)):
            raise ValueError("The secondary frame must move a proper subset of the primary group")
        frame = plan["model"]["frames"][self.secondary_frame].get("parent")
        while frame:
            if frame == self.frame:
                return nested
            frame = plan["model"]["frames"][frame].get("parent")
        raise ValueError("The secondary frame must descend from the primary")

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
    resume: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}[.][0-9a-f]{64}$")


def require_solver():
    if find_spec("mujoco") is None:
        raise RuntimeError("motion analysis requires uv sync --locked --extra motion")


def analyze(request: Travel):
    """Return a diagnostic package even if travel is blocked. Never move the ledger head."""
    require_solver()
    record = verified_record(request)
    return run_sweep(request, record)


def run_sweep(request, record, original=None):
    moving = request.motion.resolve(record["plan"])
    with TemporaryDirectory(dir=outputs() / "v2") as tmp:
        root = Path(tmp)
        if original:
            from .delivery import signed_bytes

            before, selected = original
            for name in ["assembly.step", "plan.json", "source.json", "properties.json"] + [
                "part-" + k + suffix
                for k in record["plan"]["model"]["parts"]
                for suffix in (".step", ".stl")
            ]:
                (root / name).write_bytes(signed_bytes(before, selected, name))
            built = {
                "warnings": [],
                "selected": selected["run"],
                "step_sha256": selected["sha256"]["assembly.step"],
                "project": request.project,
                "branch": request.branch,
            }
        else:
            built = generate(root, record["source"], record["plan"], request.verify_spice)
        save(root, "motion-case.json", request.motion.model_dump())
        if request.resume:
            from .packages import verified_manifest

            prior, manifest, _, _ = verified_manifest(request.resume)
            if (
                manifest.get("revision") != record["revision"]
                or manifest.get("motion", {}).get("status") != "unresolved"
            ):
                raise ValueError("Resume an unresolved check on this revision")
            from .delivery import signed_bytes

            before = Motion.model_validate_json(signed_bytes(prior, manifest, "motion-case.json"))
            if (
                before.model_copy(update={"query_budget": request.motion.query_budget})
                != request.motion
            ):
                raise ValueError("Use the same motion, contacts and keepouts to resume")
            prior_report = json.loads(signed_bytes(prior, manifest, "motion.json"))
            if prior_report.get("solver") != "sweep.v2":
                raise ValueError("Run this motion again with the current solver")
            save(root, "resume.json", prior_report["pairs"][: prior_report["certified_pairs"]])
        try:
            worker("travel_check", root, timeout_s=240)
        except RuntimeError as error:
            if "worker exceeded" not in str(error):
                raise
            partial = root / "sweep-progress.json"
            progress = (
                json.loads(partial.read_bytes())
                if partial.exists()
                else {"pairs": [], "certified_pairs": 0, "query_count": 0}
            )
            save(
                root,
                "motion.json",
                {
                    **progress,
                    "solver": "sweep.v2",
                    "status": "unresolved",
                    "witness": {"reason": "worker timeout"},
                    "dynamics": None,
                },
            )
        (root / "resume.json").unlink(missing_ok=True)
        (root / "sweep-progress.json").unlink(missing_ok=True)
        report = json.loads((root / "motion.json").read_text())
        if report["status"] != "clear":
            built["warnings"].append("MOTION_" + report["status"].upper())
        built["motion"] = {
            "status": report["status"],
            "moving": moving,
            "witness": report["witness"],
            "query_count": report["query_count"],
            "unit": report.get("unit"),
            "dynamics": report["dynamics"],
            **{
                k: report[k]
                for k in (
                    "total_pairs",
                    "certified_pairs",
                    "remaining_pairs",
                    "culled",
                    "mates",
                    "scope",
                )
                if k in report
            },
        }
        if original:
            from .packages import publish_files

            return publish_files(
                root, {**built, "revision": record["revision"], "status": "preview_motion"}
            )
        return publish(root, record, built)
