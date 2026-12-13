"""Mesh the pinned STEP and solve static small-strain isotropic elasticity."""

import json
import math
import sys
from pathlib import Path

import gmsh
import numpy as np
import skfem as fem
from scipy.sparse.linalg import splu
from skfem.models.elasticity import lame_parameters, linear_elasticity

from .packages import save, sha
from .structural import StructuralPlan
from .structural_view import fields_glb, write_vtu

NAMES = ("coarse", "fine")


def mesh_step(root, plan, size, name):
    step = root / "analysis-part.step"
    if sha(step) != plan["step_sha256"]:
        raise ValueError("Analysis STEP changed since planning")
    gmsh.initialize([], readConfigFiles=False)
    try:
        for key, value in {
            "General.Terminal": 0,
            "General.NumThreads": 1,
            "Mesh.SaveAll": 1,
            "Mesh.MeshSizeMin": size,
            "Mesh.MeshSizeMax": size,
            "Mesh.ElementOrder": 1,
        }.items():
            gmsh.option.setNumber(key, value)
        model = gmsh.model
        model.add("structural_case")
        model.occ.importShapes(str(step))
        model.occ.synchronize()
        volumes = model.getEntities(3)
        if len(volumes) != 1:
            raise ValueError("The mesher did not read one solid")
        volume = volumes[0]
        if not (
            math.isclose(model.occ.getMass(*volume), plan["volume_mm3"], rel_tol=1e-6)
            and np.allclose(
                model.occ.getCenterOfMass(*volume), plan["centroid_mm"], atol=1e-5, rtol=0
            )
            and np.allclose(model.getBoundingBox(*volume), plan["bounds_mm"], atol=2e-5, rtol=0)
        ):
            raise ValueError("Gmsh STEP readback differs from the checked source solid")
        surfaces = {}
        for region, expected in plan["surfaces"].items():
            visible = [
                tag
                for dim, tag in model.getBoundary([volume], oriented=False)
                if model.getType(dim, tag) == "Plane"
                and math.isclose(model.occ.getMass(dim, tag), expected["area_mm2"], rel_tol=1e-6)
                and np.allclose(
                    model.occ.getCenterOfMass(dim, tag), expected["center_mm"], atol=1e-5, rtol=0
                )
                and np.allclose(
                    model.getBoundingBox(dim, tag), expected["bounds_mm"], atol=2e-5, rtol=0
                )
            ]
            if len(visible) != 1:
                raise ValueError(f"Gmsh cannot match exactly one STEP face for {region}")
            surfaces[region] = visible[0]
            model.setPhysicalName(2, model.addPhysicalGroup(2, visible), region)
        model.setPhysicalName(3, model.addPhysicalGroup(3, [volume[1]]), "elastic_solid")
        model.mesh.generate(3)
        tags, coords, _ = model.mesh.getNodes()
        types, _, cells = model.mesh.getElements(3)
        if list(types) != [4]:
            raise ValueError("Expected a linear tetrahedral geometry mesh")
        order = np.argsort(tags)
        sorted_tags = tags[order]

        def vertex_indices(ids):
            lookup = np.searchsorted(sorted_tags, ids)
            if np.any(lookup >= len(sorted_tags)) or not np.array_equal(sorted_tags[lookup], ids):
                raise ValueError("Mesh contains an unresolved point")
            return order[lookup]

        xyz = coords.reshape(-1, 3)
        tets = vertex_indices(cells[0]).reshape(-1, 4)
        if len(tets) > 100_000:
            raise ValueError("Tetrahedra exceed the local mesh budget")
        mesh = fem.MeshTet(np.ascontiguousarray(xyz.T), np.ascontiguousarray(tets.T))
        boundary = {tuple(sorted(mesh.facets[:, i])): i for i in mesh.boundary_facets()}
        selected = {}
        for region, tag in surfaces.items():
            dim_types, _, triangles = model.mesh.getElements(2, tag)
            if list(dim_types) != [2]:
                raise ValueError(f"The mesh for face {region} is missing triangles")
            faces = vertex_indices(triangles[0]).reshape(-1, 3)
            try:
                selected[region] = np.array([boundary[tuple(sorted(indices))] for indices in faces])
            except KeyError as error:
                raise ValueError(f"Face {region} contains a non-boundary triangle") from error
        gmsh.write(str(root / f"{name}.msh"))
        return mesh, selected
    finally:
        gmsh.finalize()


def constrain(basis, supports, facets, span, centroid):
    fixed = []
    for support in supports:
        entries = basis.get_dofs(facets=facets[support.region])
        fixed.extend(entries.all([f"u^{ord(axis) - ord('x') + 1}"]) for axis in support.fixed_axes)
    fixed = np.unique(np.concatenate(fixed))
    dofs = basis.split_indices()
    modes = np.zeros((len(fixed), 6))
    for axis, indices in enumerate(dofs):
        matching = np.isin(fixed, indices)
        q = (basis.doflocs[:, fixed[matching]].T - centroid) / span
        modes[matching, axis] = 1
        modes[matching, 3:] = np.cross(q, np.eye(3)[axis])
    if np.linalg.matrix_rank(modes, tol=1e-8) != 6:
        raise ValueError("Supports leave a rigid-body mode. Constrain another direction or face.")
    return fixed


def vector_integral(basis, vector):
    @fem.LinearForm
    def linear(v, w):
        return vector[0] * v[0] + vector[1] * v[1] + vector[2] * v[2]

    return linear.assemble(basis)


def stress_field(basis, u, lame):
    gradient = basis.interpolate(u).grad
    strain = (gradient + gradient.swapaxes(0, 1)) * 0.5
    trace = np.trace(strain, axis1=0, axis2=1)
    stress = 2 * lame[1] * strain + lame[0] * np.eye(3)[:, :, None, None] * trace
    dev = stress - np.eye(3)[:, :, None, None] * np.trace(stress, axis1=0, axis2=1) / 3
    return np.sqrt(1.5 * (dev**2).sum(axis=(0, 1))).max(axis=1)


def resultant(basis, vector, centroid):
    force = np.zeros(3)
    moment = np.zeros(3)
    for i, indices in enumerate(basis.split_indices()):
        values = vector[indices]
        force[i] = values.sum()
        positions = basis.doflocs[:, indices].T - centroid
        moment += np.cross(positions, np.eye(3)[i] * values[:, None]).sum(axis=0)
    return force, moment


def run_mesh(root, plan, request, size, tag):
    mesh, facets = mesh_step(root, plan, size, tag)
    basis = fem.Basis(mesh, fem.ElementVector(fem.ElementTetP2()), intorder=4)
    if basis.N > request.mesh.max_dofs:
        raise ValueError(f"{tag.capitalize()} mesh has {basis.N} DOFs, above the declared budget")
    volume = float(basis.dx.sum())
    geom_change = abs(volume / plan["volume_mm3"] - 1)
    if geom_change > 0.01:
        raise ValueError("Tetrahedral volume differs from STEP by more than 1 percent")
    span = max(np.ptp(mesh.p, axis=1))
    centroid = np.array(plan["centroid_mm"])
    fixed = constrain(basis, request.supports, facets, span, centroid)
    free = np.setdiff1d(np.arange(basis.N), fixed)
    if not len(free):
        raise ValueError("Supports fixed every degree of freedom")
    surfaces = {
        name: fem.FacetBasis(mesh, basis.elem, facets=selected, intorder=4)
        for name, selected in facets.items()
    }
    areas = {name: float(face.dx.sum()) for name, face in surfaces.items()}
    for name, area in areas.items():
        if not math.isclose(area, plan["surfaces"][name]["area_mm2"], rel_tol=1e-3):
            raise ValueError(f"Meshed face area differs from checked CAD for {name}")
    material = request.material
    lame = lame_parameters(material.young_mpa, material.poisson)
    stiffness = linear_elasticity(*lame).assemble(basis)
    solver = splu(stiffness[free][:, free].tocsc())
    fields = {
        "points_mm": mesh.p.T,
        "tets": mesh.t.T,
        "dof_points_mm": basis.doflocs.T,
        "fixed": fixed,
    }
    results = {}
    for load in request.loads:
        gravity = np.array(load.body_acceleration_m_s2) * material.density_kg_m3 * 1e-9
        force = vector_integral(basis, gravity) if np.any(gravity) else np.zeros(basis.N)
        applied = [(centroid, gravity * volume)] if np.any(gravity) else []
        for action in load.actions:
            name = action.region
            if action.kind == "force":
                vector = np.array(action.vector_n)
            else:
                vector = (
                    -action.compression_mpa
                    * areas[name]
                    * np.array(plan["surfaces"][name]["outward"])
                )
            force += vector_integral(surfaces[name], vector / areas[name])
            applied.append((np.array(plan["surfaces"][name]["center_mm"]), vector))
        scale = sum(np.linalg.norm(v) for _, v in applied)
        if np.linalg.norm(force) <= 1e-12 or scale == 0:
            raise ValueError(f"Load {load.id}: actions cancel on the mesh")
        u = np.zeros(basis.N)
        u[free] = solver.solve(force[free])
        internal = stiffness @ u
        reaction = internal - force
        rf, rm = resultant(basis, reaction, centroid)
        expected_force = sum((v for _, v in applied), start=np.zeros(3))
        expected_moment = sum((np.cross(p - centroid, v) for p, v in applied), start=np.zeros(3))
        work, energy = float(u @ force), float(u @ internal)
        errors = {
            "free_residual": float(
                np.linalg.norm(reaction[free]) / max(1e-12, np.linalg.norm(force))
            ),
            "force_balance": float(np.linalg.norm(rf + expected_force) / scale),
            "moment_balance": float(np.linalg.norm(rm + expected_moment) / (scale * span)),
            "work_balance": abs(work - energy) / max(1e-12, abs(work)),
        }
        if not np.isfinite(u).all() or work <= 0 or max(errors.values()) > 2e-5:
            raise ArithmeticError(f"Structural solution did not balance: {load.id} {errors}")
        displacement = u[basis.nodal_dofs].T
        mag = np.linalg.norm(displacement, axis=1)
        vm = stress_field(basis, u, lame)
        all_displacement = np.column_stack(basis.split_indices())
        maximum = float(np.linalg.norm(u[all_displacement], axis=1).max())
        means = {
            name: [
                float(vector_integral(face, direction) @ u / areas[name]) for direction in np.eye(3)
            ]
            for name, face in surfaces.items()
        }
        row = {
            "displacement_max_mm": maximum,
            "sampled_von_mises_peak_mpa": float(vm.max()),
            "mean_region_displacement_mm": means,
            "reaction_n": rf.tolist(),
            "reaction_moment_nmm": rm.tolist(),
            "applied_force_n": expected_force.tolist(),
            "strain_energy_nmm": energy / 2,
            "checks": errors,
        }
        results[load.id] = row
        fields[load.id + "_u_dofs_mm"] = u
        fields[load.id + "_u_vertex_mm"] = displacement
        fields[load.id + "_mises_tet_mpa"] = vm
        if tag == "fine":
            row["views"] = fields_glb(
                root,
                mesh,
                displacement,
                mag,
                vm,
                request.display_scale,
                load.id,
                request.occurrence,
            )
            path = root / f"field-{load.id}.vtu"
            write_vtu(path, mesh.p.T, mesh.t.T, displacement, vm)
            row["vtu"] = path.name
    np.savez_compressed(root / f"fields-{tag}.npz", **fields)
    return {
        "size_mm": size,
        "tetrahedra": int(mesh.nelements),
        "dofs": int(basis.N),
        "fixed_dofs": len(fixed),
        "mesh_volume_mm3": volume,
        "volume_relative_error": geom_change,
        "region_areas_mm2": areas,
        "loads": results,
    }


def run(root):
    plan = json.loads((root / "analysis-case.json").read_text())
    request = StructuralPlan.model_validate_json(json.dumps(plan["inputs"]))
    meshes = {
        name: run_mesh(root, plan, request, getattr(request.mesh, name + "_mm"), name)
        for name in NAMES
    }
    rows = []
    for load in request.loads:
        coarse, fine = (meshes[name]["loads"][load.id] for name in NAMES)
        changes = {
            key: abs(fine[key] - coarse[key]) / max(abs(fine[key]), 1e-12)
            for key in ("displacement_max_mm", "sampled_von_mises_peak_mpa")
        }
        required_displacement = (
            changes["displacement_max_mm"] <= request.mesh.displacement_relative_tolerance
        )
        required_stress = (
            load.max_von_mises_mpa is None
            or changes["sampled_von_mises_peak_mpa"] <= request.mesh.stress_relative_tolerance
        )
        checks = [
            {
                "metric": key,
                "demand": max(coarse[key], fine[key]),
                "limit": limit,
                "passed": max(coarse[key], fine[key]) <= limit,
            }
            for key, limit in (
                ("displacement_max_mm", load.max_displacement_mm),
                ("sampled_von_mises_peak_mpa", load.max_von_mises_mpa),
            )
            if limit is not None
        ]
        status = (
            "unresolved_mesh"
            if not (required_displacement and required_stress)
            else "over_limit"
            if any(not row["passed"] for row in checks)
            else "within_limits"
            if checks
            else "solved"
        )
        rows.append(
            {
                "id": load.id,
                "status": status,
                "coarse": coarse,
                "fine": fine,
                "relative_change": changes,
                "limits": checks,
            }
        )
    states = {row["status"] for row in rows}
    status = (
        "unresolved_mesh"
        if "unresolved_mesh" in states
        else "over_limit"
        if "over_limit" in states
        else "within_limits"
        if states == {"within_limits"}
        else "solved"
    )
    summary = {
        "status": status,
        "occurrence": plan["occurrence"],
        "load_count": len(rows),
        "fine_tetrahedra": meshes["fine"]["tetrahedra"],
        "fine_dofs": meshes["fine"]["dofs"],
    }
    save(
        root,
        "analysis-result.json",
        {
            "version": "static-elastic-result.v1",
            "source": plan["source"],
            "summary": summary,
            "step_sha256": plan["step_sha256"],
            "units": plan["units"],
            "surfaces": plan["surfaces"],
            "material": request.material.model_dump(),
            "loads": rows,
            "meshes": {
                name: {k: v for k, v in row.items() if k != "loads"} for name, row in meshes.items()
            },
            "solver": {"gmsh": gmsh.__version__, "scikit_fem": fem.__version__, "element": "TetP2"},
            "scope": [
                "Single isotropic solid with small-strain static elasticity",
                "Straight-sided tetrahedral CAD mesh",
                "Stress peaks sampled at quadrature points and sensitive to edge singularities",
            ],
            "hardware_qualified": False,
        },
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    try:
        run(root)
    except ValueError as error:
        save(root, "analysis-result.json", {"diagnostic": str(error)})
