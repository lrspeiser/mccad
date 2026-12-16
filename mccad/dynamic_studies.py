"""Public, product-independent schemas for spatial tests. Distances use millimetres unless specified."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .assembly_edit import Handle
from .experiments import experiment
from .validation import Strict
from .video import Label

Positive = Annotated[float, Field(gt=0, le=1e7)]
Reading = Annotated[list[Positive], Field(min_length=2, max_length=2)]


class Compliance(Strict):
    mass_kg: float = Field(ge=0.001, le=10)
    force_at_ten_percent_n: float = Field(gt=0.01, le=5000)
    exponent: float = Field(ge=1, le=3)
    damping_ratio: float = Field(ge=0, le=1.5)
    sliding_mu: float = Field(ge=0.005, le=2)
    rolling_ratio: float = Field(ge=0, le=0.2)


class CompressionTest(Strict):
    diameter_mm: float = Field(ge=5, le=1200)
    mass_kg: float = Field(ge=0.001, le=10)
    force_curve: list[Reading] = Field(
        min_length=3, max_length=200, description="Indentation in mm and compressive force in N"
    )
    rebounds: list[Reading] = Field(
        min_length=1, max_length=12, description="Release height and first rebound height, in mm"
    )
    pulls: list[Reading] = Field(
        min_length=1, max_length=40, description="Normal force and steady sliding force in N"
    )
    rolling_pulls: list[Reading] = Field(
        min_length=1, max_length=40, description="Normal force and steady rolling force in N"
    )
    provenance: Literal["bench", "synthetic", "simulation"]


class Transfer3D(Strict):
    handle: Handle = Field(description="Signed guide_study with frozen finalists")
    passages: Handle = Field(description="Original guide_observe used by the study")
    material: Compliance | None = None
    material_handle: Handle | None = None
    track_handle: Handle | None = None
    event_s: float | None = Field(default=None, ge=0, le=3600)
    relation: int = Field(default=0, ge=0, le=7)
    comparisons: int = Field(default=16, ge=3, le=36)
    seed: int = Field(default=917, ge=0, le=20000000)
    roller_radius_mm: float = Field(gt=0, le=900)
    roller_mass_kg: float | None = Field(default=None, ge=0.001, le=100)
    roller_center_d: float = Field(ge=0.1, le=6)
    drum_half_d: float = Field(default=0.32, gt=0.05, le=6)
    crown_mm: float = Field(ge=0, le=300)
    torque_nm: float = Field(gt=0, le=1000)
    speed_ratio: float = Field(gt=0.02, le=5)
    entry_drop_d: float = Field(ge=0, le=1, default=0.02)
    timestep_ms: float = Field(ge=0.2, le=2, default=1)
    stacked: bool = True
    sensitivity_fits: int = Field(
        default=1,
        ge=1,
        le=10,
        description="Maximum number of early fits within 10 percent of minimum loss to replay on matched trials",
    )
    fit_candidates: int = Field(default=40, ge=8, le=100)

    @model_validator(mode="after")
    def validate_contact(self):
        if self.event_s is not None and self.track_handle is None:
            raise ValueError("Select a signed video track for an event check")
        if bool(self.material) == bool(self.material_handle):
            raise ValueError("Select exactly one material source")
        if self.crown_mm >= self.roller_radius_mm:
            raise ValueError("The roller axis must be below the transport deck")
        return self


class Optics(Strict):
    handle: Handle
    projection: Annotated[
        list[Annotated[list[float], Field(min_length=4, max_length=4)]],
        Field(min_length=3, max_length=3),
    ]
    offset_s: float = Field(default=0, ge=-3600, le=3600)
    track: int | None = Field(default=None, ge=1)


class MultiCamera(Strict):
    views: list[Optics] = Field(min_length=2, max_length=5)
    time_tolerance_s: float = Field(default=0.008, gt=0, le=0.1)
    reprojection_px: float = Field(default=2, gt=0, le=10)
    min_angle_deg: float = Field(default=4, ge=0.5, le=45)

    @model_validator(mode="after")
    def independent(self):
        if len({v.handle for v in self.views}) != len(self.views):
            raise ValueError("Use independent camera sources")
        return self


class Stock(Strict):
    name: Label
    density_kg_m3: float = Field(ge=20, le=24000)
    yield_mpa: Positive
    modulus_gpa: Positive


class Bearing(Strict):
    name: Label
    bore_mm: Positive
    outside_mm: Positive
    width_mm: Positive
    radial_n: Positive


class PowerTrain(Strict):
    motor_rpm: Positive
    motor_nm: Positive
    efficiency: float = Field(gt=0, le=1)
    ratios: list[Positive] = Field(min_length=1, max_length=16)
    bearings: list[Bearing] = Field(min_length=1, max_length=12)
    stock: list[Stock] = Field(min_length=1, max_length=10)
    spans_mm: list[Positive] = Field(min_length=1, max_length=12)
    radial_load_n: Positive
    max_deflection_mm: Positive
    min_factor: float = Field(ge=1, le=30)
    target_rpm: Positive
    required_nm: Positive
    arm_lengths_mm: list[Positive] = Field(min_length=1, max_length=12)
    arm_width_mm: Positive
    arm_thickness_mm: Positive
    tip_force_n: Positive
    min_reach_mm: Positive
    max_speed_error: float = Field(default=0.15, ge=0, le=1)


class Redesign(Strict):
    handle: Handle
    candidates: int = Field(default=120, ge=4, le=240)
    pairs: int = Field(default=10, ge=4, le=24)
    crown_range_mm: Reading
    speed_ratio_range: Reading
    radius_range_mm: Reading
    drum_position_d: Reading
    torque_range_nm: Reading
    seed: int = Field(default=12117, ge=0, le=10000000)

    @model_validator(mode="after")
    def bounds(self):
        for bounds in [
            self.crown_range_mm,
            self.speed_ratio_range,
            self.radius_range_mm,
            self.drum_position_d,
            self.torque_range_nm,
        ]:
            if bounds[1] < bounds[0]:
                raise ValueError("Specify lower and upper bounds in order")
        if (
            self.radius_range_mm[0] <= self.crown_range_mm[1]
            or self.speed_ratio_range[1] > 5
            or self.drum_position_d[1] > 6
            or self.radius_range_mm[1] > 900
            or self.torque_range_nm[1] > 1000
        ):
            raise ValueError("Check roller and motor ranges")
        return self


DYNAMIC_TYPES = {
    "material-identify": CompressionTest,
    "transfer-3d": Transfer3D,
    "stereo-reconstruct": MultiCamera,
    "transfer-redesign": Redesign,
    "drive-redesign": PowerTrain,
}


def material_identify(request: CompressionTest) -> dict[str, object]:
    """Fit a compressible round object's force, damping, sliding and rolling response. Return residuals and a signed parameter set."""
    return experiment(request, "material-identify")


def transfer_3d(request: Transfer3D) -> dict[str, object]:
    """Fit early visible passages and compare frozen guide candidates in three dimensions with compliant contacts, spin, stacking and a driven drum."""
    return experiment(request, "transfer-3d")


def stereo_reconstruct(request: MultiCamera) -> dict[str, object]:
    """Synchronize two to five calibrated video tracks and triangulate a visible target. Report missing and ill-conditioned observations."""
    return experiment(request, "stereo-reconstruct")


def transfer_redesign(request: Redesign) -> dict[str, object]:
    """Search roller diameter, placement, drive and guide choices. Test the finalist on new paired cases and export a STEP study."""
    return experiment(request, "transfer-redesign")


def drive_redesign(request: PowerTrain) -> dict[str, object]:
    """Search bearings, stock materials, span, gear reductions and lever lengths. Check stiffness and working loads, export a STEP concept."""
    return experiment(request, "drive-redesign")
