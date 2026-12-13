"""Static bolted connection cases tied to a checked CAD revision."""

import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Instance
from .cad_evidence import CADSource, pin_cad
from .packages import publish, publish_files, save
from .revisions import FeatureID
from .validation import Strict

Position = Annotated[float, Field(ge=-5000, le=5000)]
Vector = Annotated[list[Position], Field(min_length=3, max_length=3)]
Axis = Annotated[list[float], Field(min_length=3, max_length=3)]
Span = Annotated[float, Field(gt=0, le=1000)]
Force = Annotated[float, Field(gt=0, le=1e7)]
Note = Annotated[str, Field(min_length=1, max_length=240)]


class JointFrame(Strict):
    origin_mm: Vector = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    x_axis: Axis = Field(default_factory=lambda: [1.0, 0.0, 0.0])
    normal: Axis = Field(default_factory=lambda: [0.0, 0.0, 1.0])

    @model_validator(mode="after")
    def orthonormal(self):
        if (
            abs(math.hypot(*self.x_axis) - 1) > 1e-8
            or abs(math.hypot(*self.normal) - 1) > 1e-8
            or abs(sum(a * b for a, b in zip(self.x_axis, self.normal, strict=True))) > 1e-8
        ):
            raise ValueError("Joint X and normal must be orthogonal unit directions")
        return self


class JointMember(Strict):
    occurrence: Instance
    bearing_allowable_mpa: float = Field(gt=0, le=5000)
    min_ligament_mm: Span
    thickness_minus_mm: float = Field(default=0, ge=0, le=10)
    bore_diameter_minus_mm: float = Field(default=0, ge=0, le=5)
    radial_position_error_mm: float = Field(default=0, ge=0, le=5)
    basis: Note


class BoltSite(Strict):
    id: FeatureID
    bolt: Instance
    nut: Instance | None = None
    xy_mm: list[Position] = Field(min_length=2, max_length=2)


class JointThreads(Strict):
    thread_from_tip_mm: Span
    axial_allowance_mm: float = Field(default=0, ge=0, le=20)
    minimum_engagement_mm: Span
    pullout_allowable_n: Force
    basis: Note


class BoltProperties(Strict):
    designation: Note
    diameter_mm: float = Field(gt=0, le=100)
    diameter_plus_mm: float = Field(default=0, ge=0, le=5)
    net_shear_area_mm2: Span
    tensile_area_mm2: Span
    shear_allowable_mpa: float = Field(gt=0, le=5000)
    tensile_allowable_mpa: float = Field(gt=0, le=5000)
    threads: JointThreads | None = None
    basis: Note

    @model_validator(mode="after")
    def areas_and_engagement(self):
        gross = math.pi * self.diameter_mm**2 / 4
        if max(self.net_shear_area_mm2, self.tensile_area_mm2) > gross + 1e-8:
            raise ValueError("Net areas must fit within the nominal bolt shank")
        if self.threads and self.threads.minimum_engagement_mm > (
            self.threads.thread_from_tip_mm - self.threads.axial_allowance_mm
        ):
            raise ValueError("Threaded length cannot supply the declared minimum engagement")
        return self


class ClampInterval(Strict):
    kind: Literal["retained_clamp"]
    minimum_n: Force
    maximum_n: Force
    basis: Note

    @model_validator(mode="after")
    def ordered(self):
        if self.minimum_n > self.maximum_n:
            raise ValueError("Clamp bounds must be increasing")
        return self


class TorqueInterval(Strict):
    kind: Literal["torque_estimate"]
    minimum_nm: float = Field(gt=0, le=10000)
    maximum_nm: float = Field(gt=0, le=10000)
    minimum_nut_factor: float = Field(gt=0, le=2)
    maximum_nut_factor: float = Field(gt=0, le=2)
    retained_min_fraction: float = Field(gt=0, le=1)
    basis: Note

    @model_validator(mode="after")
    def ordered(self):
        if self.minimum_nm > self.maximum_nm or self.minimum_nut_factor > self.maximum_nut_factor:
            raise ValueError("Torque and nut factor bounds must be increasing")
        return self


class FrictionScreen(Strict):
    clamp: Annotated[ClampInterval | TorqueInterval, Field(discriminator="kind")]
    minimum_coefficient: float = Field(gt=0, le=1)
    require_no_slip: bool = True
    basis: Note


class JointTool(Strict):
    radius_mm: Span
    height_mm: Span


class JointLoad(Strict):
    id: FeatureID
    at_mm: Vector
    force_n: Annotated[
        list[float],
        Field(min_length=3, max_length=3, description="Force in local joint X, Y and normal axes."),
    ]
    factor: float = Field(default=1, ge=1, le=20)

    @model_validator(mode="after")
    def load_range(self):
        fx, fy, fz = self.force_n
        if not 0 < math.hypot(fx, fy, fz) <= 1e7 or fz < 0:
            raise ValueError(
                "Supply a nonzero load within 10 MN and a nonnegative separating force"
            )
        return self


class JointDegradation(Strict):
    id: FeatureID
    missing: list[FeatureID] = Field(default_factory=list, max_length=16)
    clamp_fraction: dict[FeatureID, Annotated[float, Field(ge=0, le=1)]] = Field(
        default_factory=dict, max_length=16
    )


class JointCase(Strict):
    source: CADSource
    frame: JointFrame = Field(default_factory=JointFrame)
    lower: JointMember
    upper: JointMember
    sites: list[BoltSite] = Field(min_length=2, max_length=16)
    bolts: BoltProperties
    loads: list[JointLoad] = Field(min_length=1, max_length=8)
    friction: FrictionScreen | None = None
    head_tool: JointTool | None = None
    min_radial_clearance_mm: float = Field(default=0, ge=0, le=10)
    include_single_losses: bool = True
    degraded: list[JointDegradation] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def distinct(self):
        names = [self.lower.occurrence, self.upper.occurrence]
        ids = {site.id for site in self.sites}
        for site in self.sites:
            names.append(site.bolt)
            if site.nut:
                names.append(site.nut)
            if self.bolts.threads and not site.nut:
                raise ValueError("Model a retention nut for every declared thread engagement check")
        if len(set(names)) != len(names) or len(ids) != len(self.sites):
            raise ValueError("Name each site, member, bolt and nut once")
        if len({load.id for load in self.loads}) != len(self.loads):
            raise ValueError("Use unique load case IDs")
        reserved = {"intact"} | {f"loss_{site.id}" for site in self.sites}
        scenario_ids = {scenario.id for scenario in self.degraded}
        if reserved & scenario_ids or len(scenario_ids) != len(self.degraded):
            raise ValueError(
                "Use distinct degradation IDs separate from intact and automatic loss cases"
            )
        for scenario in self.degraded:
            missing = set(scenario.missing)
            fractions = set(scenario.clamp_fraction)
            if (
                not (missing or fractions)
                or not missing | fractions <= ids
                or missing & fractions
                or len(missing) != len(scenario.missing)
            ):
                raise ValueError("Degradation must name distinct existing sites")
            if fractions and not self.friction:
                raise ValueError("Clamp degradation requires a clamp input")
        return self


def joint_check(request: JointCase):
    cad = pin_cad(request.source)
    selected = [request.lower.occurrence, request.upper.occurrence]
    selected.extend(name for site in request.sites for name in (site.bolt, site.nut) if name)
    missing = set(selected) - cad.occurrences
    if missing:
        raise ValueError(f"Unresolved joint occurrences: {', '.join(sorted(missing))}")
    if request.head_tool and len(cad.occurrences) > 512:
        raise ValueError(
            "Head tool sweep is limited to a checked assembly of up to 512 occurrences"
        )
    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temp:
        root = Path(temp)
        built = cad.stage(root, viewer=True)
        save(root, "joint-case.json", {"pin": cad.pin, "inputs": request.model_dump()})
        worker("joint_case_worker", root)
        report = json.loads((root / "joint-check.json").read_text())
        summary = {key: report[key] for key in ("status", "fit", "worst", "case_summary")}
        if report["status"] != "within_inputs":
            built["warnings"].append("JOINT_" + report["status"].upper())
        built.update(joint_check=summary, status="joint_review")
        return publish(root, cad.record, built) if cad.record else publish_files(root, built)
