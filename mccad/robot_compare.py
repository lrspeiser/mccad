"""Pinned mechanical inputs and a shared performance task for a robot study."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from pydantic import Field, model_validator

from .api import outputs, worker
from .cad_evidence import CADSource, pin_cad
from .design_workflow import WorkflowProject
from .packages import publish_files, save
from .validation import Strict

Point3 = Annotated[
    list[Annotated[float, Field(ge=-50000, le=50000)]], Field(min_length=3, max_length=3)
]
Name = Annotated[str, Field(min_length=1, max_length=128)]
Kg = Annotated[float, Field(gt=0, le=1000)]


class RobotModule(Strict):
    """Translate a complete donor group onto an aligned receiver datum (+Y forward, +Z up)."""

    members: list[Name] = Field(min_length=1, max_length=256)
    mount: Name
    datum_mm: Point3
    interface: Name
    target: Name
    seats: list[Name] = Field(
        default_factory=list,
        max_length=32,
        description="Each of these members must individually touch the receiver mount.",
    )

    @model_validator(mode="after")
    def group(self):
        if (
            len(set(self.members)) != len(self.members)
            or self.mount in self.members
            or not {self.target, *self.seats} <= set(self.members)
        ):
            raise ValueError(
                "Use unique donor members including the target and seats, excluding the receiver mount"
            )
        return self


class DriveSpec(Strict):
    """Illustrative aggregate DC motor constants at 12 V. Supply robot-specific values."""

    stall_force_n: float = Field(default=900, gt=0, le=20000)
    stall_current_a: float = Field(default=600, gt=0, le=3000)
    free_speed_mps: float = Field(default=5, gt=0.1, le=30)
    current_limit_a: float = Field(default=200, gt=0, le=2000)
    auxiliary_a: float = Field(default=10, ge=0, le=200)
    extra_mass_per_corner_kg: float = Field(default=0, ge=0, le=50)
    extra_mass_height_mm: float = Field(default=50.8, ge=0, le=2000)


class RobotInputs(Strict):
    id: str = Field(pattern="^[a-z][a-z0-9_-]{0,27}$")
    center_mm: Point3 = Field(
        description="Ground point below center of rectangular wheel footprint. All parts use +Y forward and +Z up."
    )
    track_mm: float = Field(gt=10, le=5000)
    wheelbase_mm: float = Field(gt=10, le=5000)
    module: RobotModule | None = None
    density_kg_m3: float | None = Field(default=None, gt=0, le=30000)
    mass_override_kg: dict[Name, Kg] = Field(default_factory=dict, max_length=512)
    drive: DriveSpec = Field(default_factory=DriveSpec)


class RobotDesign(RobotInputs):
    source: CADSource

    @model_validator(mode="after")
    def density(self):
        if self.source.kind == "native" and self.density_kg_m3:
            raise ValueError(
                "Native CAD already specifies densities. Override individual masses instead."
            )
        return self


class RobotMission(Strict):
    distance_m: float = Field(default=5, gt=0.05, le=50)
    turn_deg: float = Field(default=90, ge=1, le=360)
    max_width_mm: float | None = Field(default=None, gt=0, le=10000)
    min_target_top_mm: float | None = Field(default=None, gt=0, le=10000)
    max_mass_kg: float | None = Field(default=None, gt=0, le=1000)
    max_sprint_s: float | None = Field(default=None, gt=0, le=15)
    max_turn_s: float | None = Field(default=None, gt=0, le=15)
    max_stop_m: float | None = Field(default=None, gt=0, le=100)
    min_bus_v: float = Field(default=7, ge=0, le=16)
    friction: float = Field(default=1.05, ge=0.15, le=3)
    rolling: float = Field(default=0.02, ge=0, le=0.1)
    open_v: float = Field(default=12.6, ge=9, le=16)
    battery_mohm: float = Field(default=15, ge=1, le=100)
    require_spice: bool = False


class RobotComparison(WorkflowProject):
    robots: list[RobotDesign] = Field(min_length=2, max_length=6)
    mission: RobotMission = Field(default_factory=RobotMission)
    hybrids: bool = True

    @model_validator(mode="after")
    def unique(self):
        if len({r.id for r in self.robots}) != len(self.robots):
            raise ValueError("Give each robot a unique ID")
        if self.mission.min_target_top_mm and not all(r.module for r in self.robots):
            raise ValueError("Specify a target on each design for a height goal")
        return self


def robot_compare(request: RobotComparison) -> dict[str, object]:
    """Compare 2–6 native revisions or checked STEP assemblies under a common mission. Rebuild and test ordered module swaps. Return ranked STEP, GLB, simulation evidence and rejection reasons. No project head changes."""
    pins = [pin_cad(r.source) for r in request.robots]
    total = 0
    for r, p in zip(request.robots, pins, strict=True):
        names = set(r.mass_override_kg)
        if m := r.module:
            names.update([m.mount, *m.members])
        if missing := names - p.occurrences:
            raise ValueError(f"Unknown occurrences on {r.id}: {sorted(missing)[:5]}")
        if (
            r.source.kind == "exchange"
            and not r.density_kg_m3
            and p.occurrences - set(r.mass_override_kg)
        ):
            raise ValueError("Provide density or all occurrence masses for imported STEP")
        total += len(p.occurrences)
    if total > 2400:
        raise ValueError("Compare subassemblies up to 2400 total occurrences")
    parent = outputs() / "v2"
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent) as work:
        root = Path(work)
        data = request.model_dump()
        for row, p in zip(data["robots"], pins, strict=True):
            row["source"] = p.pin
        save(root, "inputs.json", data)
        with TemporaryDirectory(dir=root) as sources:
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = []
                for i, p in enumerate(pins):
                    path = Path(sources) / str(i)
                    path.mkdir()
                    jobs.append(pool.submit(copy_context().run, p.stage, path, viewer=False))
                for job in jobs:
                    job.result()
            worker("robot_worker", root, sources, timeout_s=900)
        comparison = json.loads((root / "robot-comparison.json").read_text())
        from .robot_hybrid import attach_sources

        attach_sources(root, comparison, request.robots, pins)
        save(root, "robot-comparison.json", comparison)
        revisions = [
            p.pin["revision"]
            for p in pins
            if p.pin.get("project") == request.project and p.pin.get("branch") == request.branch
        ]
        return publish_files(
            root,
            {
                "status": "robot_comparison",
                "project": request.project,
                "branch": request.branch,
                "revisions": revisions,
                "comparison": comparison,
            },
        )
