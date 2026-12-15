"""Portable video measurements. Workspaces own uploads and signed results, never remote URLs."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Digest, Handle, Instance
from .cad_ingest import UploadSource, upload_path
from .packages import publish_files, save, sha, verified_manifest
from .validation import Strict

Coord = Annotated[float, Field(ge=-100000, le=100000)]
Point = Annotated[list[Coord], Field(min_length=2, max_length=2)]
Box = Annotated[list[Annotated[int, Field(ge=0, le=1440)]], Field(min_length=4, max_length=4)]
Label = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,24}$")]
Time = Annotated[float, Field(ge=0, le=3600)]


class Clip(UploadSource):
    format: Literal["video"] = "video"


class VideoInspect(Strict):
    clip: Clip
    times_s: list[Time] = Field(default_factory=list, max_length=18)
    long_edge: int = Field(default=960, ge=240, le=1440)


class Color(Strict):
    rgb: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    hue_tolerance_deg: float = Field(default=16, ge=1, le=90)
    saturation_min: int = Field(default=105, ge=0, le=255)
    saturation_max: int = Field(default=255, ge=1, le=255)
    value_min: int = Field(default=65, ge=0, le=255)

    @model_validator(mode="after")
    def thresholds(self):
        if self.saturation_max < self.saturation_min:
            raise ValueError("Inverted saturation range")
        return self


class Zone(Strict):
    name: Label
    box: Box = Field(description="x0,y0,x1,y1 in the upright inspection frame")
    threshold: float = Field(default=0.23, gt=0, le=1)
    min_samples: int = Field(default=2, ge=1, le=30)


class Window(Strict):
    start_s: Time
    end_s: Time

    @model_validator(mode="after")
    def ordered(self):
        if self.end_s <= self.start_s:
            raise ValueError("Use a positive time interval")
        return self


class Transfer(Strict):
    upstream: Label
    downstream: Label
    max_gap_s: float = Field(default=2, ge=0.1, le=600)
    active: list[Window] = Field(
        default_factory=list,
        max_length=50,
        description="Optional verified command-on windows. Omission means unknown command state.",
    )


class Landmark(Strict):
    pixel: Point
    xy_mm: Point


class Registration(Strict):
    """Fixed planar camera, translating STEP occurrence, same physical revision."""

    source: Digest
    same_revision: Literal[True]
    moving: Instance
    obstacles: list[Instance] = Field(default_factory=list, max_length=12)
    landmarks: list[Landmark] = Field(
        min_length=5,
        max_length=20,
        description="First four span the plane. Remaining points independently check mapping.",
    )
    start_marker_mm: Point
    expected_delta_mm: Point
    tolerance_mm: float = Field(gt=0, le=1000)
    marker_uncertainty_px: float = Field(gt=0, le=25, default=2)
    max_check_error_mm: float = Field(default=2, gt=0, le=20)
    samples: int = Field(default=31, ge=3, le=101)


class VideoTrack(VideoInspect):
    reference_s: Time = 0
    fps: int = Field(default=15, ge=2, le=60)
    interval: Window | None = None
    anchors: list[Box] = Field(
        default_factory=list,
        max_length=8,
        description="Stationary texture patches. Empty means the camera is assumed fixed.",
    )
    roi: Box | None = None
    color: Color | None = None
    template: Box | None = None
    difference_threshold: int = Field(default=45, ge=5, le=225)
    occluder: Color | None = None
    occlusion_limit: float = Field(default=0.25, ge=0.01, le=1)
    min_area_px: int = Field(default=150, ge=4, le=2000000)
    max_area_px: int = Field(default=2000000, ge=4, le=2000000)
    max_step_px: float = Field(default=100, ge=1, le=1500)
    min_roundness: float = Field(default=0, ge=0, le=1)
    template_score: float = Field(default=0.8, ge=0.5, le=1)
    zones: list[Zone] = Field(default_factory=list, max_length=12)
    transfers: list[Transfer] = Field(default_factory=list, max_length=8)
    cad: Registration | None = None

    @model_validator(mode="after")
    def valid(self):
        names = {z.name for z in self.zones}
        if len(names) != len(self.zones) or self.min_area_px > self.max_area_px:
            raise ValueError("Use unique zones and ordered areas")
        if self.color and self.template:
            raise ValueError("Use color, template or empty-scene difference")
        if self.times_s:
            raise ValueError("Use times_s only with video_inspect")
        for q in self.transfers:
            if q.upstream == q.downstream or not {q.upstream, q.downstream} <= names:
                raise ValueError("Select two different declared zones")
        return self


class VideoReplay(Strict):
    handle: Handle
    windows: list[Window] = Field(
        default_factory=list,
        max_length=18,
        description="Original clip seconds. Omit for full analyzed interval.",
    )
    speed: float = Field(default=1, ge=0.2, le=3)


def path(clip):
    p = upload_path(clip) / "source.video"
    if not p.is_file() or p.stat().st_size != clip.size or sha(p) != clip.sha256:
        raise ValueError("Register this exact video with artifact_register first")
    return p


def job(request, kind):
    parent = outputs() / "v2"
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent) as tmp:
        root = Path(tmp)
        if kind == "replay":
            src, manifest, _, _ = verified_manifest(request.handle)
            if manifest.get("variant") != "video-track":
                raise ValueError("Expected a video-track handle")
            for name in ["request.json", "observations.json", "diagnosis.json", "info.json"]:
                if sha(src / name) != manifest["sha256"][name]:
                    raise ValueError("Changed tracking evidence")
                (root / name).write_bytes((src / name).read_bytes())
            save(
                root, "edit.json", request.model_dump(exclude={"handle"}) | {"run": manifest["run"]}
            )
        else:
            save(root, "request.json", request.model_dump())
        worker("video_worker", root, kind, timeout_s=1500)
        if (root / "invalid.json").is_file():
            raise ValueError(json.loads((root / "invalid.json").read_bytes())["detail"])
        summary = json.loads((root / "summary.json").read_bytes())
        return publish_files(
            root, {"variant": "video-" + kind, "status": "review_only", "summary": summary}
        )


def video_inspect(request: VideoInspect) -> dict[str, object]:
    """Sample timestamped upright frames from a registered MP4/MOV. Read sheet.jpg or frame-NN.jpg via artifact_read and select tracking features."""
    return job(request, "inspect")


def video_track(request: VideoTrack) -> dict[str, object]:
    """Track color, texture, or departures from a clean frame. Measure passages, interruptions and optional registered STEP travel. No URL or local paths."""
    return job(request, "track")


def video_replay(request: VideoReplay) -> dict[str, object]:
    """Render the original frames with observed tracks, gates, uncertainty and CAD evidence. Read annotated.mp4 via artifact_read."""
    return job(request, "replay")
