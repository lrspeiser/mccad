"""Solve isotropic steady heat conduction with flux, convection and temperature boundaries."""

import json
import math
import sys
from pathlib import Path

import gmsh
import numpy as np
import skfem as fem
from scipy.sparse.linalg import splu
from skfem.models.poisson import laplace, mass

from .analysis_mesh import mesh_step
from .packages import save
from .structural_view import BINS, boundary_triangles, colors, surface_view, write_grid
from .thermal import Convection, FixedTemperature, HeatInput, ThermalPlan


@fem.LinearForm
def integrate_shape(v, _):
    return v


def solve_mesh(root, plan, request, name):
    mesh, facets = mesh_step(
        root, plan, getattr(request.mesh, name + "_mm"), name, physical_name="thermal_solid"
    )
    basis = fem.Basis(mesh, fem.ElementTetP1(), intorder=2)
    if basis.N > request.mesh.max_dofs:
        raise ValueError(
            f"{name.capitalize()} thermal mesh has {basis.N} DOFs, above the declared budget"
        )
    volume = float(basis.dx.sum())
    if not math.isclose(volume, plan["volume_mm3"], rel_tol=0.01):
        raise ValueError("Tetrahedral volume differs from STEP by more than 1 percent")

    # Geometry uses mm, so conductivity is W/(mm K) and film coefficient is W/(mm² K).
    k = request.material.conductivity_w_m_k * 1e-3
    matrix = laplace.assemble(basis) * k
    source = integrate_shape.assemble(basis) * (request.volume_heat_w / volume)
    reference = next(
        item.temperature_c if isinstance(item, FixedTemperature) else item.ambient_c
        for item in request.boundaries
        if isinstance(item, (FixedTemperature, Convection))
    )
    readings = {}
    fixed = {}
    heat_in = request.volume_heat_w
    for item in request.boundaries:
        face = fem.FacetBasis(mesh, basis.elem, facets=facets[item.region], intorder=2)
        area = float(face.dx.sum())
        if not math.isclose(area, plan["surfaces"][item.region]["area_mm2"], rel_tol=1e-3):
            raise ValueError(f"Meshed face area differs from checked CAD for {item.region}")
        integral = integrate_shape.assemble(face)
        readings[item.region] = (area, integral)
        if isinstance(item, FixedTemperature):
            value = item.temperature_c - reference
            for index in basis.get_dofs(facets=facets[item.region]).all():
                if index in fixed and fixed[index] != value:
                    raise ValueError("Temperature faces impose conflicting values on shared nodes")
                fixed[index] = value
        elif isinstance(item, Convection):
            film = item.film_w_m2_k * 1e-6
            matrix = matrix + mass.assemble(face) * film
            source += film * (item.ambient_c - reference) * integral
        else:
            source += item.heat_w * integral / area
            heat_in += item.heat_w

    constrained = np.array(list(fixed), dtype=int)
    free = np.setdiff1d(np.arange(basis.N), constrained)
    if not len(free):
        raise ValueError("Temperature boundaries fix every thermal node")
    shift = np.zeros(basis.N)
    shift[constrained] = list(fixed.values())
    rhs = source[free] - matrix[free][:, constrained] @ shift[constrained]
    shift[free] = splu(matrix[free][:, free].tocsc()).solve(rhs)
    temperature = shift + reference
    residual = matrix @ shift - source
    thermostat = float(-residual[constrained].sum())
    faces = {}
    convective = 0.0
    for item in request.boundaries:
        area, integral = readings[item.region]
        average = float(integral @ shift / area + reference)
        entry = {"mean_c": average, "area_mm2": area, "kind": item.kind}
        if isinstance(item, Convection):
            rejected = item.film_w_m2_k * 1e-6 * area * (average - item.ambient_c)
            entry["heat_out_w"] = rejected
            convective += rejected
        elif isinstance(item, HeatInput):
            entry["heat_in_w"] = item.heat_w
        faces[item.region] = entry
    imbalance = abs(heat_in - convective - thermostat)
    free_residual = float(np.linalg.norm(residual[free], ord=1))
    tolerance = 1e-7 * max(1.0, abs(heat_in), abs(convective), abs(thermostat))
    if not np.isfinite(temperature).all() or max(imbalance, free_residual) > tolerance:
        raise ArithmeticError(f"Thermal heat balance failed on {name} mesh: {imbalance:.6g} W")

    flux = (-k * 1e6 * basis.interpolate(shift).grad.mean(axis=2)).T
    np.savez_compressed(
        root / f"thermal-{name}.npz",
        points_mm=mesh.p.T,
        tets=mesh.t.T,
        temperature_c=temperature,
        heat_flux_w_m2=flux,
    )
    metrics = {
        "nodes": int(basis.N),
        "tetrahedra": int(mesh.nelements),
        "mesh_volume_mm3": volume,
        "min_temperature_c": float(temperature.min()),
        "max_temperature_c": float(temperature.max()),
        "facets": faces,
        "heat_balance": {
            "heat_in_w": heat_in,
            "convection_out_w": convective,
            "thermostat_out_w": thermostat,
            "imbalance_w": imbalance,
            "free_residual_w": free_residual,
        },
        "mesh": f"{name}.msh",
        "fields": f"thermal-{name}.npz",
    }
    return metrics, mesh, temperature, flux


def run(root):
    plan = json.loads((root / "analysis-case.json").read_text())
    if plan["version"] != "steady-thermal.v1":
        raise ValueError("A thermal solve requires the revision-pinned thermal plan")
    request = ThermalPlan.model_validate(plan["inputs"])
    coarse, *_ = solve_mesh(root, plan, request, "coarse")
    fine, mesh, temperature, flux = solve_mesh(root, plan, request, "fine")
    change = max(
        abs(coarse["max_temperature_c"] - fine["max_temperature_c"]),
        abs(coarse["min_temperature_c"] - fine["min_temperature_c"]),
        *(
            abs(value["mean_c"] - fine["facets"][name]["mean_c"])
            for name, value in coarse["facets"].items()
        ),
    )
    peak = max(coarse["max_temperature_c"], fine["max_temperature_c"])
    limit = request.max_temperature_c
    if change > request.mesh.temperature_tolerance_c:
        status = "unresolved_mesh"
    elif limit is None:
        status = "solved"
    else:
        status = "within_limits" if peak <= limit else "over_limit"

    triangles, _ = boundary_triangles(mesh)
    lower, upper = fine["min_temperature_c"], fine["max_temperature_c"]
    # An isothermal body uses one color. Otherwise color comes from the fine nodal field.
    face_mean = temperature[triangles].mean(axis=1)
    bins = np.zeros(len(triangles), dtype=int)
    if upper - lower > 1e-9:
        bins = np.clip(((face_mean - lower) * BINS / (upper - lower)).astype(int), 0, BINS - 1)
    surface_view(root / "thermal-view.glb", mesh.p.T, triangles, bins, colors(), plan["occurrence"])
    write_grid(
        root / "thermal-field.vtu",
        mesh.p.T,
        mesh.t.T,
        {"temperature_C": temperature},
        {"heat_flux_W_m2": flux},
    )
    summary = {
        "status": status,
        "occurrence": plan["occurrence"],
        "max_temperature_c": peak,
        "limit_c": limit,
        "mesh_change_c": change,
        "mesh_tolerance_c": request.mesh.temperature_tolerance_c,
    }
    save(
        root,
        "thermal-result.json",
        {
            "version": "steady-thermal-result.v1",
            "summary": summary,
            "source": plan["source"],
            "step_sha256": plan["step_sha256"],
            "inputs": plan["inputs"],
            "coarse": coarse,
            "fine": fine,
            "view": {
                "file": "thermal-view.glb",
                "min_c": lower,
                "max_c": upper,
                "colors": colors(),
            },
            "volume_field": "thermal-field.vtu",
            "solver": {
                "mesher": gmsh.__version__,
                "fem": fem.__version__,
                "basis": "linear tetrahedral Galerkin",
            },
            "evidence": "numerical",
        },
    )


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    try:
        run(directory)
    except (ValueError, ArithmeticError, RuntimeError) as error:
        save(directory, "thermal-result.json", {"diagnostic": str(error)})
