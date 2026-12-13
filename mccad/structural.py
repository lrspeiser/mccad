"""Plan signed static structural cases and replay them against exact STEP inputs."""

import json
import math
import shutil
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Handle, Instance
from .cad_evidence import CADSource, pin_cad
from .packages import publish, publish_files, save, sha, verified_manifest
from .revisions import FeatureID
from .validation import Strict

Vector = Annotated[list[float], Field(min_length=3, max_length=3)]
Axis = Literal["x", "y", "z"]


class ElasticMaterial(Strict):
    name: str = Field(min_length=1, max_length=120)
    young_mpa: float = Field(gt=0, le=10_000_000)
    poisson: float = Field(ge=0, le=0.45)
    density_kg_m3: float = Field(gt=0, le=100_000)
    basis: str = Field(min_length=1, max_length=320)


class CADFace(Strict):
    point_mm: Vector
    outward: Vector

    @model_validator(mode="after")
    def surface(self):
        if math.hypot(*self.point_mm) > 12_000:
            raise ValueError("Face query is outside the supported world coordinates")
        if abs(math.hypot(*self.outward) - 1) > 1e-7:
            raise ValueError("Use a unit outward normal")
        return self


class SurfaceSupport(Strict):
    region: FeatureID
    fixed_axes: list[Axis] = Field(
        default_factory=lambda: ["x", "y", "z"], min_length=1, max_length=3
    )

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.fixed_axes)) != len(self.fixed_axes):
            raise ValueError("Repeat each fixed axis only once")
        return self


class SurfaceForce(Strict):
    kind: Literal["force"]
    region: FeatureID
    vector_n: Vector

    @model_validator(mode="after")
    def force(self):
        if not 0 < math.hypot(*self.vector_n) <= 10_000_000:
            raise ValueError("Supply a nonzero force up to 10 MN")
        return self


class SurfacePressure(Strict):
    kind: Literal["pressure"]
    region: FeatureID
    compression_mpa: float = Field(gt=0, le=1000)


ForceAction = Annotated[SurfaceForce | SurfacePressure, Field(discriminator="kind")]


class StructuralLoad(Strict):
    id: FeatureID
    actions: list[ForceAction] = Field(default_factory=list, max_length=12)
    body_acceleration_m_s2: Vector = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    max_displacement_mm: float | None = Field(default=None, gt=0, le=1000)
    max_von_mises_mpa: float | None = Field(default=None, gt=0, le=20_000)

    @model_validator(mode="after")
    def applied(self):
        acceleration = math.hypot(*self.body_acceleration_m_s2)
        if acceleration > 1000 or (not self.actions and acceleration == 0):
            raise ValueError("Apply a surface load or body acceleration up to 1000 m/s²")
        return self


class StructuralMesh(Strict):
    coarse_mm: float = Field(ge=0.25, le=250)
    fine_mm: float = Field(ge=0.15, le=125)
    displacement_relative_tolerance: float = Field(default=0.05, gt=0, le=0.2)
    stress_relative_tolerance: float = Field(default=0.15, gt=0, le=0.3)
    max_dofs: int = Field(default=90_000, ge=1000, le=150_000)

    @model_validator(mode="after")
    def refine(self):
        if not self.fine_mm <= self.coarse_mm * 0.8:
            raise ValueError("Use a fine mesh at least 20 percent smaller than the coarse mesh")
        return self


class StructuralPlan(Strict):
    source: CADSource
    occurrence: Instance
    material: ElasticMaterial | None = None
    regions: dict[FeatureID, CADFace] = Field(min_length=1, max_length=16)
    supports: list[SurfaceSupport] = Field(min_length=1, max_length=8)
    loads: list[StructuralLoad] = Field(min_length=1, max_length=6)
    mesh: StructuralMesh
    display_scale: float = Field(default=1, ge=1, le=100)

    @model_validator(mode="after")
    def named_regions(self):
        used = {support.region for support in self.supports}
        used.update(action.region for load in self.loads for action in load.actions)
        if used != set(self.regions):
            raise ValueError("Supply exactly the regions referenced by supports and loads")
        if len({load.id for load in self.loads}) != len(self.loads):
            raise ValueError("Use distinct structural load IDs")
        if len({support.region for support in self.supports}) != len(self.supports):
            raise ValueError("Declare each support face once")
        return self


class RunStructural(Strict):
    plan: Handle


class ReadStructural(Strict):
    handle: Handle
    load: FeatureID | None = None


def read_signed(root, manifest, name):
    expected = manifest["sha256"].get(name)
    file = root / name
    if not expected or not file.is_file():
        raise ValueError(f"Signed structural evidence is missing or changed: {name}")
    data = file.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"Signed structural evidence is missing or changed: {name}")
    return json.loads(data)


def case_plan(request: StructuralPlan):
    cad = pin_cad(request.source)
    if request.occurrence not in cad.occurrences:
        raise ValueError(f"Unknown analysis occurrence: {request.occurrence}")
    lock = None
    if cad.record:
        part = cad.record["plan"]["model"]["occurrences"][request.occurrence]["part"]
        materials = cad.record.get("metadata", {}).get("materials", {})
        lock = materials.get("parts", {}).get(part)
    selected = lock["material"] if lock else None
    if request.material is None:
        if not selected or selected["young_mpa"] is None or selected["poisson"] is None:
            raise ValueError(
                "Supply elastic properties or use a locked material with complete elastic data"
            )
        request = request.model_copy(
            update={
                "material": ElasticMaterial(
                    name=selected["name"],
                    young_mpa=selected["young_mpa"],
                    poisson=selected["poisson"],
                    density_kg_m3=selected["density_kg_m3"],
                    basis=selected["source"],
                )
            }
        )
    elif selected and not math.isclose(
        request.material.density_kg_m3, selected["density_kg_m3"], rel_tol=1e-6
    ):
        raise ValueError("Analysis density differs from the material locked to this revision")
    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temp:
        root = Path(temp)
        built = cad.stage(root, viewer=True)
        save(
            root,
            "analysis-input.json",
            {"pin": cad.pin, "request": request.model_dump(), "material_lock": lock},
        )
        worker("structural_geometry", root)
        report = json.loads((root / "analysis-case.json").read_text())
        if report.get("diagnostic"):
            raise ValueError(report["diagnostic"])
        built.update(
            status="structural_plan",
            structural_plan={
                "occurrence": request.occurrence,
                "surfaces": report["surfaces"],
                "volume_mm3": report["volume_mm3"],
                "load_count": len(request.loads),
            },
        )
        return publish(root, cad.record, built) if cad.record else publish_files(root, built)


def analysis_run(request: RunStructural):
    source, manifest, _, _ = verified_manifest(request.plan)
    if manifest.get("status") != "structural_plan":
        raise ValueError("Use a signed structural case plan")
    read_signed(source, manifest, "analysis-case.json")
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        names = ["analysis-case.json", "analysis-part.step", "assembly.step"]
        names.extend(
            name
            for name in ("assembly.glb", "robot.glb", "plan.json", "provenance.json")
            if name in manifest["sha256"]
        )
        for name in names:
            expected = manifest["sha256"].get(name)
            if not expected:
                raise ValueError(f"Structural plan is missing {name}")
            dest = root / name
            shutil.copyfile(source / name, dest)
            if sha(dest) != expected:
                raise ValueError(f"Signed structural evidence changed: {name}")
        worker("structural_solve", root, timeout_s=240)
        report = json.loads((root / "analysis-result.json").read_text())
        if report.get("diagnostic"):
            raise ValueError(report["diagnostic"])
        pinned = {
            k: manifest[k]
            for k in ("source", "revision", "branch", "solids", "mass_g")
            if k in manifest
        }
        return publish_files(
            root,
            pinned
            | {
                "status": "structural_review",
                "analysis_plan": manifest["run"],
                "structural": report["summary"],
            },
        )


def analysis_result(request: ReadStructural):
    root, manifest, _, _ = verified_manifest(request.handle)
    if manifest.get("status") != "structural_review":
        raise ValueError("Select a signed structural result")
    report = read_signed(root, manifest, "analysis-result.json")
    if request.load:
        case = next((case for case in report["loads"] if case["id"] == request.load), None)
        if case is None:
            raise ValueError(f"Unknown structural load: {request.load}")
        report["loads"] = [case]
    return report
