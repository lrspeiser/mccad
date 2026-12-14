"""Plan and replay steady heat transfer on an exact CAD solid."""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import worker
from .assembly_edit import Handle, Instance
from .cad_evidence import CADSource, pin_cad
from .delivery import BundleRef, copy_checked, signed_bytes
from .eda import workdir
from .packages import publish, publish_files, save, verified_manifest
from .revisions import FeatureID
from .structural import CADFace
from .validation import Strict

Temperature = Annotated[float, Field(ge=-273.15, le=5000)]
Power = Annotated[float, Field(ge=0, le=1_000_000)]


class ThermalMaterial(Strict):
    name: str = Field(min_length=1, max_length=120)
    conductivity_w_m_k: float = Field(gt=0, le=10_000)
    basis: str = Field(min_length=1, max_length=320)


class FixedTemperature(Strict):
    kind: Literal["temperature"]
    region: FeatureID
    temperature_c: Temperature


class Convection(Strict):
    kind: Literal["convection"]
    region: FeatureID
    ambient_c: Temperature
    film_w_m2_k: float = Field(gt=0, le=100_000)


class HeatInput(Strict):
    kind: Literal["heat_input"]
    region: FeatureID
    heat_w: Annotated[float, Field(gt=0, le=1_000_000)]


class ThermalMesh(Strict):
    coarse_mm: float = Field(ge=0.25, le=250)
    fine_mm: float = Field(ge=0.15, le=125)
    temperature_tolerance_c: float = Field(default=0.25, gt=0, le=25)
    max_dofs: int = Field(default=45_000, ge=50, le=100_000)

    @model_validator(mode="after")
    def refine(self):
        if self.fine_mm > self.coarse_mm * 0.8:
            raise ValueError("Use a fine mesh at least 20 percent smaller than the coarse mesh")
        return self


Boundary = Annotated[FixedTemperature | Convection | HeatInput, Field(discriminator="kind")]


class ThermalPlan(Strict):
    source: CADSource
    occurrence: Instance
    material: ThermalMaterial
    regions: dict[FeatureID, CADFace] = Field(min_length=1, max_length=16)
    boundaries: list[Boundary] = Field(min_length=1, max_length=16)
    volume_heat_w: Power = 0
    max_temperature_c: Temperature | None = None
    mesh: ThermalMesh

    @model_validator(mode="after")
    def check_boundaries(self):
        names = {item.region for item in self.boundaries}
        if names != set(self.regions) or len(names) != len(self.boundaries):
            raise ValueError("Assign one boundary to every named region")
        if all(isinstance(item, HeatInput) for item in self.boundaries):
            raise ValueError("THERMAL_NO_SINK: provide a fixed temperature or convection boundary")
        return self


class RunThermal(Strict):
    plan: Handle


def thermal_case_plan(request: ThermalPlan):
    cad = pin_cad(request.source)
    if request.occurrence not in cad.occurrences:
        raise ValueError(f"Unknown thermal analysis occurrence: {request.occurrence}")
    with workdir() as temp:
        root = Path(temp)
        built = cad.stage(root, viewer=True)
        save(
            root,
            "analysis-input.json",
            {"pin": cad.pin, "request": request.model_dump(), "thermal": True},
        )
        worker("structural_geometry", root)
        report = json.loads((root / "analysis-case.json").read_text())
        if report.get("diagnostic"):
            raise ValueError(report["diagnostic"])
        built.update(
            status="thermal_plan",
            cad_source=cad.pin,
            thermal_plan={
                "occurrence": report["occurrence"],
                "surfaces": report["surfaces"],
                "volume_mm3": report["volume_mm3"],
                "source": cad.pin,
            },
        )
        return publish(root, cad.record, built) if cad.record else publish_files(root, built)


def thermal_run(request: RunThermal):
    source, manifest, _, fingerprint = verified_manifest(request.plan)
    if manifest.get("status") != "thermal_plan":
        raise ValueError("Select a signed thermal case plan")
    with workdir() as temp:
        root = Path(temp)
        for name in ("analysis-case.json", "analysis-part.step", "assembly.step"):
            copy_checked(source, manifest, name, root / name)
        for name in ("assembly.glb", "robot.glb", "plan.json", "source.json", "provenance.json"):
            if name in manifest["sha256"]:
                copy_checked(source, manifest, name, root / name)
        worker("thermal_solve", root, timeout_s=240)
        result = json.loads((root / "thermal-result.json").read_text())
        if result.get("diagnostic"):
            raise ValueError(result["diagnostic"])
        pins = {
            name: manifest[name]
            for name in ("source", "revision", "branch", "solids", "mass_g", "cad_source")
            if name in manifest
        }
        return publish_files(
            root,
            pins
            | {
                "status": "thermal_review",
                "thermal": result["summary"],
                "thermal_plan_manifest_sha256": fingerprint,
            },
        )


def thermal_result(request: BundleRef):
    root, manifest, _, fingerprint = verified_manifest(request.handle)
    if manifest.get("status") != "thermal_review":
        raise ValueError("Select a signed thermal review")
    result = json.loads(signed_bytes(root, manifest, "thermal-result.json"))
    return {"run": manifest["run"], "manifest_sha256": fingerprint, **result}
