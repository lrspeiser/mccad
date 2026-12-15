"""Workspace-bound measurements and counterfactual mechanical studies."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Digest, Handle, Instance
from .packages import publish_files, save, sha, verified_manifest
from .validation import Strict
from .video import Clip, Color, Label, Point, Time, Window


class GuideObserve(Strict):
    handle: Handle
    entry_px: Point
    exit_px: Point
    half_width_px: float = Field(gt=2, le=1000)
    diameter_mm: float = Field(gt=0, le=3000)
    diameter_px: float = Field(gt=3, le=1440)
    diameter_range: list[float] = Field(
        default_factory=lambda: [0.73, 1.25], min_length=2, max_length=2
    )
    holdout_from_s: Time
    snippets: int = Field(default=5, ge=1, le=12)

    @model_validator(mode="after")
    def valid(self):
        if (
            not 0 < self.diameter_range[0] < self.diameter_range[1] <= 3
            or self.entry_px == self.exit_px
        ):
            raise ValueError("Use different stations and positive ordered apparent diameter bounds")
        return self


# Dimensionless coordinates in piece diameters. X downstream, Y toward turn.
Dist = Annotated[float, Field(ge=-12, le=12)]
XY = Annotated[list[Dist], Field(min_length=2, max_length=2)]


class GuideStudy(Strict):
    handle: Handle
    outer: list[XY] = Field(min_length=3, max_length=30)
    inner: list[XY] = Field(min_length=2, max_length=30)
    thickness_mm: float = Field(gt=0, le=300)
    height_mm: float = Field(gt=0, le=3000)
    finish_y: float = Field(gt=0.5, le=6)
    turn_x: float = Field(ge=-1, le=5)
    outlet_x: float = Field(gt=0.4, le=6)
    loads: list[Annotated[int, Field(ge=1, le=8)]] = Field(
        default_factory=lambda: [1, 3, 5], min_length=1, max_length=4
    )
    variations: int = Field(default=120, ge=3, le=320)
    evaluation_pairs: int = Field(default=8, ge=3, le=30)
    seed: int = Field(default=1, ge=0, le=2000000)
    offset_limit: float = Field(gt=0, le=0.45, default=0.25)
    nominal_grip: float = Field(ge=0.01, le=1, default=0.28)
    deadline_s: float = Field(gt=0.3, le=60, default=10)
    exit_half_width: float = Field(default=0.65, ge=0.05, le=5)
    entry_min: float = Field(default=-0.028, ge=-4, le=4)
    entry_max: float = Field(default=0.07, ge=-4, le=4)
    spacing: float = Field(default=1.07, ge=1, le=3)
    blend_length: float = Field(default=0.62, ge=0.05, le=6)
    response_s: float = Field(default=0.14, ge=0.05, le=2)
    lateral_drive: float = Field(default=1.04, ge=0.05, le=1.6)
    residual_drive: float = Field(default=0.13, ge=0, le=1)
    lateral_bias: float = Field(default=0.08, ge=-1, le=1)
    turn_jitter: float = Field(default=0.14, ge=0, le=1)

    @model_validator(mode="after")
    def distinct(self):
        if self.entry_max < self.entry_min or self.entry_max >= self.finish_y:
            raise ValueError("Entry range must be ordered and upstream of exit")
        if len(set(self.loads)) != len(self.loads):
            raise ValueError("Use distinct load cases")
        return self


class RigBody(Strict):
    name: Label
    moving: Instance
    markers: list[Color] = Field(min_length=2, max_length=2)
    # Centers of two painted marks in the initial CAD pose.
    marks_mm: list[Point] = Field(min_length=2, max_length=2)
    parent: Label | None = None


class RigTrack(Strict):
    clip: Clip
    source: Digest
    same_revision: Literal[True]
    reference: Instance
    hole_radius_mm: float = Field(gt=0, le=2000)
    dot_min_px: int = Field(ge=2, le=200, default=4)
    dot_max_px: int = Field(ge=3, le=300, default=30)
    dark_max: int = Field(ge=1, le=250, default=65)
    registration_error_px: float = Field(gt=0, le=12, default=2)
    pair_error_mm: float = Field(gt=0, le=100, default=2)
    long_edge: int = Field(ge=240, le=1440, default=960)
    fps: int = Field(ge=3, le=60, default=20)
    interval: Window | None = None
    bodies: list[RigBody] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def check(self):
        names = set()
        labels = {self.reference}
        colors = set()
        for b in self.bodies:
            if b.moving in labels or b.name in names or b.parent and b.parent not in names:
                raise ValueError("Use distinct occurrences, with parents listed first")
            if b.marks_mm[0] == b.marks_mm[1]:
                raise ValueError("Separate the tracking marks")
            labels.add(b.moving)
            names.add(b.name)
            for c in b.markers:
                if c.rgb.lower() in colors:
                    raise ValueError("Each marker needs a distinct color")
                colors.add(c.rgb.lower())
        return self


class ClockTie(Strict):
    video_s: Time
    log_s: float


class SignalSample(Strict):
    t: float
    command: float
    speed: float
    current_a: float = Field(ge=0)


class SignalSync(Strict):
    handle: Handle
    ties: list[ClockTie] = Field(min_length=1, max_length=16)
    samples: list[SignalSample] = Field(min_length=2, max_length=30000)
    channel: Label
    max_gap_s: float = Field(gt=0, le=30, default=0.25)
    time_error_s: float = Field(gt=0, le=2, default=0.03)
    active_min: float = Field(gt=0)
    slow_max: float = Field(ge=0)
    high_current_a: float = Field(gt=0)
    speed_unit: Literal["rpm", "mm/s", "deg/s", "m/s"]
    window: Window | None = None
    provenance: Literal["bench", "synthetic", "simulation"]


_TYPES = {
    "guide-observe": GuideObserve,
    "guide-study": GuideStudy,
    "video-rig": RigTrack,
    "video-signals": SignalSync,
}


def upstream(handle, allowed):
    source, meta, _, _ = verified_manifest(handle)
    if meta.get("variant") not in allowed:
        raise ValueError("Incorrect upstream study type")

    def read(name):
        p = source / name
        if not p.is_file() or sha(p) != meta["sha256"].get(name):
            raise ValueError("Upstream study data changed")
        return json.loads(p.read_bytes())

    return meta, read


def experiment(cfg, kind):
    parent = outputs() / "v2"
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent) as tmp:
        root = Path(tmp)
        save(root, "input.json", cfg.model_dump())
        worker("experiment_worker", root, kind, timeout_s=1500)
        (root / "input.json").unlink()
        if (root / "invalid.json").exists():
            raise ValueError(json.loads((root / "invalid.json").read_bytes())["detail"])
        request = cfg.model_dump(exclude={"handle"})
        for key in (
            "passages",
            "track_handle",
            "material_handle",
            "survey_handle",
            "design_handle",
            "reference_handle",
        ):
            if key in request:
                ref = request.pop(key)
                if ref:
                    request[key + "_run"] = ref.split(".")[0]
        for view in request.get("views", []):
            view["source_run"] = view.pop("handle").split(".")[0]
        if hasattr(cfg, "handle"):
            request["source_run"] = cfg.handle.split(".")[0]
        save(root, "settings.json", request)
        return publish_files(
            root,
            {
                "variant": kind,
                "status": "review_only",
                "summary": json.loads((root / "summary.json").read_bytes()),
            },
        )


def guide_observe(request: GuideObserve) -> dict[str, object]:
    """Measure continuous trajectories between image stations in a signed video_track. Split early and late crossings, then replay them."""
    return experiment(request, "guide-observe")


def guide_study(request: GuideStudy) -> dict[str, object]:
    """Fit motion, vary a guide, compare matched MuJoCo trials and export CAD from a signed guide_observe study. Coordinates in piece diameters."""
    return experiment(request, "guide-study")


def video_rig(request: RigTrack) -> dict[str, object]:
    """Match an asymmetric hole pattern in a STEP part to video, follow coupled planar rigid bodies and return pose STEP, joint traces and replay."""
    return experiment(request, "video-rig")


def video_signals(request: SignalSync) -> dict[str, object]:
    """Synchronize timestamped command, speed and current with signed video_track or video_rig evidence. Annotate missing data and possible drive interruptions."""
    return experiment(request, "video-signals")
