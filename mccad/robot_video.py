"""Turn timestamped observations into auditable timing and registered pose checks."""

import itertools
import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .articulation import Angle, Handle, checked
from .validation import Strict

Pixel = Annotated[float, Field(ge=0, lt=65536)]
Point = Annotated[list[Pixel], Field(min_length=2, max_length=2)]


class SideCalibration(Strict):
    """Known pose with the marker on the arm, from a locked side view of the same CAD revision."""

    pivot: Point
    reference: Point
    reference_deg: Angle
    sign: Literal[-1, 1] = 1
    localization_error_px: float = Field(default=2, gt=0, le=25)

    @model_validator(mode="after")
    def validate_scale(self):
        if math.dist(self.pivot, self.reference) <= 10 * self.localization_error_px:
            raise ValueError("Increase projected marker separation or improve localization")
        return self


class Trial(Strict):
    start_frame: int = Field(ge=0, le=10000000)
    end_frame: int = Field(ge=0, le=10000000)
    event: Literal["attempt", "deployment", "context"]
    result: Literal["received", "miss", "retry", "intervention", "unknown"] = "unknown"
    continuous_visibility: bool = False
    stop_marker: Point | None = None
    note: str = Field(max_length=240, default="")

    @model_validator(mode="after")
    def order(self):
        if self.start_frame >= self.end_frame:
            raise ValueError("End after start")
        if self.result != "unknown" and self.event != "attempt":
            raise ValueError("Score only a known attempt")
        if self.stop_marker and self.event != "deployment":
            raise ValueError("Mark a deployed endpoint")
        return self


class VideoReview(Strict):
    clip_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    view: Literal["match", "oblique", "top", "locked-side"]
    fps: float = Field(
        gt=0, le=10000, description="Recorded frames per second, before any slow motion conversion"
    )
    trials: list[Trial] = Field(min_length=1, max_length=300)
    motion: Handle | None = None
    calibration: SideCalibration | None = None
    same_revision: bool = False

    @model_validator(mode="after")
    def evidence(self):
        if self.motion and not self.same_revision:
            raise ValueError("Only compare the same mechanism and revision")
        if self.calibration and (self.view != "locked-side" or not self.motion):
            raise ValueError("A calibrated comparison requires a locked side view and motion run")
        if any(t.stop_marker for t in self.trials) and not self.calibration:
            raise ValueError("Missing side calibration")
        for event in ["attempt", "deployment"]:
            entries = sorted((t.start_frame, t.end_frame) for t in self.trials if t.event == event)
            if any(a[1] > b[0] for a, b in itertools.pairwise(entries)):
                raise ValueError("Separate trials of the same type in this clip")
        return self


def wrapped(deg):
    return (deg + 180) % 360 - 180


def angle_check(cal, marker, stop):
    def theta(p):
        return math.atan2(cal.pivot[1] - p[1], p[0] - cal.pivot[0])

    r0, r1 = [math.dist(cal.pivot, p) for p in [cal.reference, marker]]
    err = cal.localization_error_px
    if r1 <= 10 * err or abs(r1 - r0) > 4 * err:
        return {"unresolved": "Check marker identity, projection and camera motion"}
    angle = wrapped(
        cal.reference_deg + cal.sign * math.degrees(theta(marker) - theta(cal.reference))
    )
    tol = math.degrees(sum(math.asin(2 * err / r) for r in [r0, r1]))
    return {
        "angle_deg": angle,
        "difference_from_stop_deg": wrapped(angle - stop),
        "pixel_error_bound_deg": tol,
        "resolves_difference": abs(wrapped(angle - stop)) > tol,
    }


def robot_video_review(request: VideoReview) -> dict[str, object]:
    """Review annotations from one original constant-rate clip. Time visible attempts and compare calibrated side markers to a signed CAD stop. No URL fetch or automatic detection."""
    motion = checked(request.motion, "intake-motion", "summary.json") if request.motion else None
    observations = []
    results = {}
    for t in request.trials:
        rec = t.model_dump() | {
            "start_s": t.start_frame / request.fps,
            "elapsed_s": (t.end_frame - t.start_frame) / request.fps,
        }
        if t.event == "attempt":
            result = t.result if t.continuous_visibility else "unknown"
            rec["credited_result"] = result
            results[result] = results.get(result, 0) + 1
        if t.stop_marker and t.continuous_visibility:
            rec["pose"] = angle_check(request.calibration, t.stop_marker, motion["stop_deg"])
        observations.append(rec)
    n = sum(results.values()) - results.get("unknown", 0)
    return {
        "clip_id": request.clip_id,
        "view": request.view,
        "fps": request.fps,
        "motion_run": request.motion.split(".")[0] if motion else None,
        "timing_resolution_s": 1 / request.fps,
        "observations": observations,
        "counts": results,
        "visible_attempts": n,
        "received_fraction_visible_only": results.get("received", 0) / n if n else None,
        "scope": "User annotations. Count attempts only with a visible outcome throughout. Retries are individual attempts. Pixel bounds exclude distortion, reference and perspective error. No failure attribution or unobserved outcomes.",
    }
