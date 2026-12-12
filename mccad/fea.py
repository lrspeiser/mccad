"""Independent STEP -> tetrahedra -> linear elasticity check for the demo carrier.
Only run on trusted local bundles. No CadQuery import in this process.
"""

import hashlib
import json
import sys
from pathlib import Path
from typing import Literal

import gmsh
import numpy as np
import skfem as fem
from pydantic import BaseModel, ConfigDict, Field
from skfem.models.elasticity import lame_parameters, linear_elasticity


class Material(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    density_kg_m3: float = Field(gt=0)
    young_mpa: float = Field(gt=0)
    nu: float = Field(gt=-1, lt=0.5)
    yield_mpa: float = Field(gt=0)


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: Literal["cantilever.v1"]
    step_sha256: str
    support: Literal["clamp x=0"]
    load: Literal["traction x=span and body force, both toward -Z"]
    span_mm: float = Field(gt=0)
    volume_mm3: float = Field(gt=0)
    end_load_n: float = Field(gt=0)
    acceleration_m_s2: float = Field(gt=0)
    material: Material


def tetrahedra(step, case, size):
    if hashlib.sha256(step.read_bytes()).hexdigest() != case.step_sha256:
        raise ValueError("case does not describe this STEP file")
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        model = gmsh.model
        model.add("carrier")
        model.occ.importShapes(str(step))
        model.occ.synchronize()
        volumes = model.getEntities(3)
        if len(volumes) != 1 or not np.isclose(
            model.occ.getMass(*volumes[0]), case.volume_mm3, rtol=1e-6
        ):
            raise ValueError("single solid and matching volume required")
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size)
        model.mesh.generate(3)
        tags, xyz, _ = model.mesh.getNodes()
        types, _, nodes = model.mesh.getElements(3)
        if list(types) != [4]:
            raise ValueError("linear tetrahedral mesh required")
        order = np.argsort(tags)
        cells = order[np.searchsorted(tags[order], nodes[0])].reshape(-1, 4)
        return fem.MeshTet(
            np.ascontiguousarray(xyz.reshape(-1, 3).T), np.ascontiguousarray(cells.T)
        )
    finally:
        gmsh.finalize()


@fem.LinearForm
def down(v, w):
    return -v[2]


def simulate(root: Path, size_mm: float = 6):
    """Return mean displacement over the loaded end and reaction balance."""
    if not 2 <= size_mm <= 12:
        raise ValueError("mesh size outside local range")
    case = Case.model_validate_json((root / "case.json").read_text())
    mesh = tetrahedra(root / "carrier.step", case, size_mm)
    if not np.allclose([mesh.p[0].min(), mesh.p[0].max()], [0, case.span_mm], rtol=0, atol=1e-6):
        raise ValueError("incorrect span or axis")

    def end_at(x):
        ids = mesh.boundary_facets()
        matches = np.all(abs(mesh.p[0, mesh.facets[:, ids]] - x) < 1e-6, axis=0)
        if not matches.any():
            raise ValueError("end plane missing")
        return ids[matches]

    element = fem.ElementVector(fem.ElementTetP2())
    basis = fem.Basis(mesh, element)
    if basis.N > 250000:
        raise ValueError("mesh exceeds local solve budget")
    tip = fem.FacetBasis(mesh, element, facets=end_at(case.span_mm))
    fixed = basis.get_dofs(facets=end_at(0)).all()
    area = tip.dx.sum()
    if not np.allclose([basis.dx.sum(), area * case.span_mm], [case.volume_mm3] * 2, rtol=1e-5):
        raise ValueError("expected a constant section with full end loading")
    m = case.material
    stiffness = linear_elasticity(*lame_parameters(m.young_mpa, m.nu)).assemble(basis)
    mean_down = down.assemble(tip) / area
    force = (
        mean_down * case.end_load_n
        + down.assemble(basis) * m.density_kg_m3 * 1e-9 * case.acceleration_m_s2
    )
    u = fem.solve(*fem.condense(stiffness, force, D=fixed))
    # Vector DOFs are interleaved by direction. Sum only the constrained Z reactions.
    reaction = stiffness @ u - force
    z_fixed = np.intersect1d(fixed, basis.split_indices()[2])
    imbalance = abs(reaction[z_fixed].sum() + force.sum()) / abs(force.sum())
    tip_mm = float(mean_down @ u)
    if not (np.isfinite(tip_mm) and tip_mm > 0 and imbalance < 1e-5):
        raise ArithmeticError("invalid solution or unbalanced forces")
    return {
        "size_mm": size_mm,
        "elements": mesh.nelements,
        "dofs": int(basis.N),
        "tip_mm": tip_mm,
        "vertical_imbalance": float(imbalance),
        "gmsh": gmsh.__version__,
        "skfem": fem.__version__,
    }


if __name__ == "__main__":
    # Local file adapter for trusted STEP + case, not an agent-selected path on the server.
    print(json.dumps(simulate(Path(sys.argv[1]), float(sys.argv[2])), allow_nan=False))
