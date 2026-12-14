"""Mesh a pinned STEP solid and match named CAD regions to its boundary triangles."""

import math

import gmsh
import numpy as np
import skfem as fem

from .packages import sha


def mesh_step(root, plan, size, name, *, physical_name="elastic_solid"):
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
        model.add("analysis_case")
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
        model.setPhysicalName(3, model.addPhysicalGroup(3, [volume[1]]), physical_name)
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
