"""Signed, replayable single-hinge intake studies on installed assemblies."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Handle, Instance
from .packages import publish_files, save, sha, verified_manifest
from .robot_fleet import FleetStudy
from .validation import Strict

Angle = Annotated[float, Field(ge=-180, le=180)]
Length = Annotated[float, Field(ge=-3000, le=3000)]
Pair = Annotated[list[Length], Field(min_length=2, max_length=2)]


class Rocker(Strict):
    """An independently pivoting upper roller carried by the main arm."""

    axis: list[Instance] = Field(min_length=2, max_length=2)
    moving: list[Instance] = Field(min_length=1, max_length=60)
    angles_deg: list[Angle] = Field(min_length=1, max_length=36)


class Hinge(Strict):
    """Angles relative to imported pose. Positive lifts the front. Axis parallel to lateral Y."""

    axis: list[Instance] = Field(
        min_length=2, max_length=2, description="Left and right shaft or concentric round hub IDs"
    )
    moving: list[Instance] = Field(min_length=1, max_length=80)
    rocker: Rocker | None = None
    stow_deg: Angle
    deploy_deg: Angle
    angle_offsets: list[Angle] = Field(
        default_factory=lambda: [-6, -4, -2, 0, 2, 4, 6], min_length=1, max_length=61
    )
    lower: Instance
    upper: Instance
    lower_core_radius_mm: float = Field(gt=0, le=250)
    upper_core_radius_mm: float = Field(gt=0, le=250)
    lower_radius_mm: float = Field(gt=0, le=250)
    upper_radius_mm: float = Field(gt=0, le=250)
    compliant: list[Instance] = Field(default_factory=list, max_length=50)
    exit_xz_mm: Pair = Field(
        description="Guide exit in deployed donor frame before any swap offset"
    )

    @model_validator(mode="after")
    def limits(self):
        if (
            self.lower_core_radius_mm > self.lower_radius_mm
            or self.upper_core_radius_mm > self.upper_radius_mm
        ):
            raise ValueError("The rigid cores must fit inside the rolling envelopes")
        if (
            self.lower == self.upper
            or self.axis[0] == self.axis[1]
            or self.stow_deg == self.deploy_deg
        ):
            raise ValueError("Supply distinct hinge references, rollers and endpoints")
        return self


class Bridge(Strict):
    """Pair of existing vertical holes at each end, in unshifted host and donor coordinates."""

    frame: Instance
    flange: Instance
    frame_xy: list[Pair] = Field(min_length=2, max_length=2)
    flange_xy: list[Pair] = Field(min_length=2, max_length=2)
    replaces: list[Instance] = Field(default_factory=list, max_length=4)
    tower_forward: bool = False
    rise_mm: float = Field(
        ge=0, le=60, default=0, description="Pad elevation above frame for existing pan or spacer"
    )
    link_z_mm: Length
    jog_x_mm: Length
    bar_mm: float = Field(ge=14, le=50, default=16)
    depth_mm: float = Field(ge=6, le=60, default=18)
    hole_mm: float = Field(ge=3, le=10, default=5.3)


class MotionConfig(Strict):
    candidate: str = Field(pattern=r"^(parent-[a-z][a-z0-9_-]{0,26}|swap-[0-9]+-[0-9]+)$")
    hinge: Hinge
    receiver_xz_mm: Pair
    receiver_ref: Instance
    receiver_moving_group: Instance | None = None
    receiver_direction_deg: Angle = 0
    receiver_datum_xz_mm: Pair | None = None
    mounts: list[Bridge] = Field(default_factory=list, max_length=2)
    source_pairs: list[Annotated[list[Instance], Field(min_length=2, max_length=2)]] = Field(
        default_factory=list, max_length=6
    )
    step_deg: float = Field(ge=1, le=15, default=4)
    od_mm: float = Field(ge=20, le=350, default=114.3)
    id_mm: float = Field(ge=0, le=350, default=101.6)
    length_mm: float = Field(ge=20, le=700, default=301.625)
    min_floor_mm: float = Field(ge=0, le=80, default=3)
    edge_margin_mm: float = Field(ge=0, le=80, default=5)
    max_flex_mm: float = Field(ge=0, le=150, default=25)
    max_free_span_mm: float = Field(ge=0, le=500, default=80)

    @model_validator(mode="after")
    def limits(self):
        if self.id_mm >= self.od_mm:
            raise ValueError("Invalid game piece bore")
        if bool(self.receiver_moving_group) != bool(self.receiver_datum_xz_mm):
            raise ValueError("Give moving receivers a group and a datum together")
        return self


class Mechanism(MotionConfig):
    study: Handle


class Repose(Strict):
    handle: Handle
    frame: int = Field(ge=0, le=360)
    rocker_sample: int | None = Field(ge=0, le=36, default=None)
    format: Literal["glb", "both", "step"] = "glb"


class Comparison(Strict):
    handles: list[Handle] = Field(min_length=2, max_length=12)


def checked(handle, variant, name):
    folder, index, _, _ = verified_manifest(handle)
    if (
        index.get("variant") != variant
        or name not in index["sha256"]
        or sha(folder / name) != index["sha256"][name]
    ):
        raise ValueError(f"Expected intact {variant} {name}")
    return json.loads((folder / name).read_bytes())


def inputs(request):
    raw = checked(request.study, "fleet-study", "inputs.json")
    study = FleetStudy.model_validate(raw)
    rows = (
        checked(request.study, "fleet-study", "study.json")["parents"]
        if request.candidate.startswith("parent-")
        else checked(request.study, "fleet-study", "candidates.json")
    )
    row = next((r for r in rows if r["id"] == request.candidate), None)
    if not row:
        raise ValueError("Unknown study configuration")
    return study, row


def job(request, pose=None):
    if pose:
        study = FleetStudy.model_validate(checked(pose.handle, "intake-motion", "inputs.json"))
        row = checked(pose.handle, "intake-motion", "candidate.json")
    else:
        study, row = inputs(request)
    parent = outputs() / "v2"
    with TemporaryDirectory(dir=parent) as tmp:
        folder = Path(tmp)
        # Do not put the access token for the originating study in downloadable files.
        save(
            folder,
            "config.json",
            request
            if pose
            else request.model_dump(exclude={"study"}) | {"study_run": request.study.split(".")[0]},
        )
        save(folder, "inputs.json", study.model_dump())
        save(folder, "candidate.json", row)
        if pose:
            save(folder, "pose.json", pose.model_dump(exclude={"handle"}))
        worker("motion_worker", folder, timeout_s=2400 if pose else 1200)
        report = json.loads((folder / "summary.json").read_text())
        return publish_files(
            folder,
            {
                "variant": "intake-pose" if pose else "intake-motion",
                "summary": report,
                "status": "review_only",
            },
        )


def robot_articulate(request: Mechanism) -> dict[str, object]:
    """Run an intake hinge from stow to deployment on a signed fleet parent or hybrid. Check sampled contacts, mount interfaces, roller sensitivity, coral passage and field routes. Return trace, mount STEP and review scene."""
    return job(request)


def robot_motion_pose(request: Repose) -> dict[str, object]:
    """Rebuild a sampled frame from a signed motion analysis, including proposed mounts. Export a viewer scene or STEP with occurrence readback."""
    config = checked(request.handle, "intake-motion", "config.json")
    if request.frame >= len(checked(request.handle, "intake-motion", "motion.json")["frames"]):
        raise ValueError("Frame is outside sampled motion")
    if request.rocker_sample is not None:
        r = checked(request.handle, "intake-motion", "handoff.json").get("rocker")
        if (
            request.frame
            != len(checked(request.handle, "intake-motion", "motion.json")["frames"]) - 1
            or not r
            or request.rocker_sample >= len(r["samples"])
        ):
            raise ValueError("Choose a sampled opening at full deployment")
    return job(config, request)


def robot_motion_compare(request: Comparison) -> dict[str, object]:
    """Compare completed parent and swap traces from the same fleet and piece. Keep mechanical blockers separate from optimistic route counts."""
    rows = []
    key = None
    for handle in request.handles:
        c = checked(handle, "intake-motion", "config.json")
        case = tuple(
            c[k]
            for k in (
                "study_run",
                "od_mm",
                "id_mm",
                "length_mm",
                "min_floor_mm",
                "edge_margin_mm",
                "max_flex_mm",
                "max_free_span_mm",
            )
        )
        if key is not None and key != case:
            raise ValueError("Use the same fleet, game piece and thresholds")
        key = case
        s = checked(handle, "intake-motion", "summary.json")
        rows.append(
            {
                k: s[k]
                for k in [
                    "candidate",
                    "stop_deg",
                    "mount_mass_kg",
                    "floor_mm",
                    "upper_engagement_mm",
                    "core_gap_mm",
                    "span_mm",
                    "contact_pairs",
                    "blockers",
                    "fixed",
                    "adjusted",
                    "conditional",
                    "recommendations",
                ]
            }
            | {"run": handle.split(".")[0]}
        )
    if len(set(request.handles)) != len(rows):
        raise ValueError("Repeated run")
    return {
        "results": rows,
        "review_only": True,
        "scope": "Conditional assumes successful acquisition and handoff. Blocked runs receive no new ground pickups in fixed or adjusted routes. No tested competition ranking.",
    }
