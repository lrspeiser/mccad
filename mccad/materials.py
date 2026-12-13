"""Find sourced material properties, stage a revision and measure a checked assembly."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field

from .api import outputs, worker
from .cad_evidence import CADSource, NativeCADSource, pin_cad
from .change import preview
from .material_data import (
    MATERIALS,
    Form,
    MassLimit,
    Material,
    MaterialID,
    MaterialLock,
    MaterialPlan,
    Process,
    StockReference,
)
from .packages import publish, publish_files, save, sha
from .project_intent import ProjectIntent
from .revisions import Branch, Key, Project, Read, Sha, Write, load
from .stock import OBSERVED, SHEETS
from .validation import Strict


class LookupMaterial(Strict):
    query: str = Field(default="", max_length=120)
    form: Form | None = None
    process: Process | None = None
    min_stock_mm: float | None = Field(default=None, gt=0, le=5000)


class SelectMaterial(Strict):
    material: MaterialID | Material
    stock_sku: str | None = Field(default=None, min_length=1, max_length=100)
    finish: str | None = Field(default=None, min_length=1, max_length=100)
    process: Process | None = None


class AssignMaterial(Strict):
    project: Project
    branch: Branch = "main"
    base: Sha
    key: Key
    parts: dict[MaterialID, SelectMaterial | None] = Field(default_factory=dict, max_length=256)
    max_mass_g: MassLimit | None = None


class MassProperties(Strict):
    source: CADSource
    exchange_materials: dict[str, SelectMaterial] = Field(default_factory=dict, max_length=256)
    max_mass_g: MassLimit | None = None


def references(material):
    return [
        StockReference(
            sku=row.sku,
            material=row.material,
            thickness_mm=row.thickness_mm,
            url=row.url,
            observed=OBSERVED,
        )
        for row in SHEETS
        if row.material == material
    ]


def lookup(request: LookupMaterial):
    terms = request.query.casefold().split()
    matches = []
    for row in MATERIALS.values():
        if (
            (request.form and request.form not in row.forms)
            or (request.process and request.process not in row.processes)
            or not all(term in f"{row.id} {row.name}".casefold() for term in terms)
        ):
            continue
        stock = references(row.id)
        if request.min_stock_mm is not None:
            stock = [entry for entry in stock if entry.thickness_mm >= request.min_stock_mm]
            if not stock:
                continue
        matches.append(
            {"material": row.model_dump(), "stock": [entry.model_dump() for entry in stock]}
        )
    return {"materials": matches}


def snapshot(selection):
    row = selection.material
    if isinstance(row, str):
        if row not in MATERIALS:
            raise ValueError(
                f"Unknown material {row}. Use material_lookup or supply a sourced entry"
            )
        row = MATERIALS[row]
    stock = None
    if selection.stock_sku:
        stock = next(
            (stock for stock in references(row.id) if stock.sku == selection.stock_sku), None
        )
        if stock is None:
            raise ValueError(f"Stock {selection.stock_sku} has no reference for material {row.id}")
    return MaterialLock(
        material=row, stock=stock, finish=selection.finish, process=selection.process
    )


def material_request(request: AssignMaterial):
    if not request.parts and "max_mass_g" not in request.model_fields_set:
        raise ValueError("Supply a material assignment or mass limit to update")
    record = load(Read(project=request.project, branch=request.branch, revision=request.base))
    metadata = ProjectIntent.model_validate(record.get("metadata", {}))
    current = metadata.materials or MaterialPlan()
    for part, selected in request.parts.items():
        if selected is None:
            current.parts.pop(part, None)
        else:
            if part not in record["plan"]["model"]["parts"]:
                raise ValueError(f"Unknown part definition: {part}")
            current.parts[part] = snapshot(selected)
    limit = request.max_mass_g if "max_mass_g" in request.model_fields_set else current.max_mass_g
    return Write(
        project=request.project,
        branch=request.branch,
        base=request.base,
        key=request.key,
        metadata=metadata.model_copy(
            update={"materials": MaterialPlan(parts=current.parts, max_mass_g=limit)}
        ),
    )


def assign(request: AssignMaterial):
    return preview(material_request(request))


def mass_properties(request: MassProperties):
    cad = pin_cad(request.source)
    if isinstance(request.source, NativeCADSource):
        if request.exchange_materials:
            raise ValueError("Use material_assign to lock materials on a native revision")
        plan = cad.record.get("metadata", {}).get("materials", {"parts": {}, "max_mass_g": None})
    else:
        plan = {
            "parts": {
                ref: snapshot(selected).model_dump()
                for ref, selected in request.exchange_materials.items()
            },
            "max_mass_g": None,
        }
    if "max_mass_g" in request.model_fields_set:
        plan = plan | {"max_mass_g": request.max_mass_g}
    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as work:
        root = Path(work)
        built = cad.stage(root, viewer=True)
        if request.exchange_materials:
            tree = json.loads((root / "edit-tree.json").read_text())
            if set(request.exchange_materials) - set(tree["definitions"]):
                raise ValueError("Material assignment references an unknown STEP definition")
        save(
            root,
            "mass-input.json",
            {"source": cad.pin, "materials": plan, "step_sha256": sha(root / "assembly.step")},
        )
        worker("mass_worker", root)
        report = json.loads((root / "mass.json").read_text())
        built.update(
            status="mass_review",
            mass_review={
                key: report[key]
                for key in (
                    "status",
                    "mass_g",
                    "known_mass_g",
                    "max_mass_g",
                    "missing_mass_count",
                    "center_mm",
                    "inertia_g_mm2",
                )
            },
        )
        return publish(root, cad.record, built) if cad.record else publish_files(root, built)
