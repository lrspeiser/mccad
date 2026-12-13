"""Report bounded repairs to selected imported BREP occurrences."""

import json
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field, model_validator

from .api import outputs
from .assembly_edit import (
    AssemblyBase,
    Instance,
    check_interference,
    installed,
    publish_revision,
    revision,
    run_exchange,
    shape_library,
)
from .imports import home, install
from .packages import publish_files, save, sha
from .revisions import Missing
from .study import digest


class HealCAD(AssemblyBase):
    method: Literal["repair_solid", "sew_closed_shell"]
    targets: list[Instance] = Field(min_length=1, max_length=24)
    scope: Literal["selected", "shared_definition"] = "selected"
    tolerance_mm: float = Field(ge=0.000001, le=0.05)

    @model_validator(mode="after")
    def unique_targets(self):
        if len(self.targets) != len(set(self.targets)):
            raise ValueError("Select each occurrence once")
        return self


class RepairBlocked(ValueError):
    def __init__(self, code, **details):
        self.report = {"code": code, **details}
        super().__init__(code)


def heal_cad(request: HealCAD):
    return run_exchange(request, "heal")


def properties(body):
    from OCP.BRep import BRep_Tool

    from .solids import extents

    faces, edges, vertices = body.Faces(), body.Edges(), body.Vertices()
    return {
        "kind": body.ShapeType(),
        "valid": body.isValid(),
        "solids": len(body.Solids()),
        "faces": len(faces),
        "edges": len(edges),
        "bounds_mm": list(extents(body)),
        "area_mm2": body.Area(),
        "volume_mm3": body.Volume() if body.ShapeType() == "Solid" else None,
        "max_brep_tolerance_mm": max(
            (BRep_Tool.Tolerance_s(s.wrapped) for s in [*faces, *edges, *vertices]), default=0
        ),
    }


def repair_shape(body, method, tolerance):
    import cadquery as cq
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_Copy,
        BRepBuilderAPI_MakeSolid,
        BRepBuilderAPI_Sewing,
    )
    from OCP.BRepLib import BRepLib
    from OCP.ShapeFix import ShapeFix_Shape
    from OCP.TopoDS import TopoDS

    kind = body.ShapeType()
    if method == "repair_solid":
        if kind != "Solid":
            raise RepairBlocked("EXPECTED_SOLID", kind=kind)
        if body.isValid() and body.Volume() > 0:
            raise RepairBlocked("ALREADY_VALID_SOLID")
        fixing = ShapeFix_Shape(BRepBuilderAPI_Copy(body.wrapped).Shape())
        fixing.SetPrecision(tolerance)
        fixing.SetMaxTolerance(tolerance)
        fixing.Perform()
        fixed = cq.Shape.cast(fixing.Shape())
        if fixed.ShapeType() != "Solid":
            raise RepairBlocked("REPAIR_CHANGED_SOLID_TYPE", kind=fixed.ShapeType())
        solid = TopoDS.Solid_s(fixed.wrapped)
    else:
        if body.Solids() or not body.Faces():
            raise RepairBlocked("EXPECTED_SURFACE_GEOMETRY", kind=kind)
        # Reject a mixed skin and loose curves. Sewing would silently drop the curves.
        faces = body.Faces()
        face_edges = {edge for face in faces for edge in face.Edges()}
        face_vertices = {vertex for face in faces for vertex in face.Vertices()}
        if set(body.Edges()) - face_edges or set(body.Vertices()) - face_vertices:
            raise RepairBlocked("UNRELATED_WIRE_OR_POINT_ON_SKIN")
        sewing = BRepBuilderAPI_Sewing(tolerance, True, True, True, False)
        sewing.SetMaxTolerance(tolerance)
        for face in faces:
            sewing.Add(BRepBuilderAPI_Copy(face.wrapped).Shape())
        sewing.Perform()
        if sewing.NbFreeEdges() or sewing.NbMultipleEdges() or sewing.SewedShape().IsNull():
            raise RepairBlocked(
                "OPEN_OR_NONMANIFOLD_SKIN",
                free_edges=sewing.NbFreeEdges(),
                nonmanifold_edges=sewing.NbMultipleEdges(),
            )
        shell = cq.Shape.cast(sewing.SewedShape())
        if shell.ShapeType() != "Shell" or not shell.Closed():
            raise RepairBlocked("EXPECTED_ONE_CLOSED_SHELL", result_kind=shell.ShapeType())
        solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(shell.wrapped)).Solid()
    if not BRepLib.OrientClosedSolid_s(solid):
        raise RepairBlocked("OPEN_OR_UNORIENTABLE_SOLID")
    return cq.Shape.cast(solid)


def boundary_distances(first, second):
    import cadquery as cq

    boundary = cq.Compound.makeCompound(second.Faces())
    points = [vertex.Center() for vertex in first.Vertices()]
    points.extend(
        edge.positionAt(fraction)
        for edge in first.Edges()
        if edge.Length() > 1e-9
        for fraction in (0.25, 0.5, 0.75)
    )
    return max(cq.Vertex.makeVertex(*point.toTuple()).distance(boundary) for point in points), len(
        points
    )


def compare(old, new, tolerance):
    before, after = properties(old), properties(new)
    bounds_delta = max(
        abs(a - b) for a, b in zip(before["bounds_mm"], after["bounds_mm"], strict=True)
    )
    area_delta = abs(after["area_mm2"] - before["area_mm2"]) / max(before["area_mm2"], 1)
    prior_volume, new_volume = before["volume_mm3"], after["volume_mm3"]
    deltas = {
        "max_bounds_delta_mm": bounds_delta,
        "relative_surface_area_change": area_delta,
        "relative_solid_volume_change": (
            abs(abs(prior_volume) - abs(new_volume)) / max(abs(prior_volume), 1)
            if prior_volume is not None and new_volume is not None
            else None
        ),
    }
    evidence = {"before": before, "after": after, "geometry_delta": deltas}
    if not after["valid"] or after["solids"] != 1 or not new_volume or new_volume <= 0:
        raise RepairBlocked("INVALID_REPAIRED_SOLID", **evidence)
    if (
        after["faces"] != before["faces"]
        or after["max_brep_tolerance_mm"] > tolerance + 1e-9
        or bounds_delta > tolerance + 1e-9
        or area_delta > 0.001
        or (deltas["relative_solid_volume_change"] or 0) > 0.001
    ):
        raise RepairBlocked("REPAIR_EXCEEDS_BOUNDS", **evidence)
    leading, count_old = boundary_distances(old, new)
    trailing, count_new = boundary_distances(new, old)
    deltas["max_sampled_boundary_delta_mm"] = max(leading, trailing)
    deltas["boundary_samples"] = count_old + count_new
    if deltas["max_sampled_boundary_delta_mm"] > tolerance + 1e-9:
        raise RepairBlocked("SAMPLED_BOUNDARY_EXCEEDS_TOLERANCE", **evidence)
    return evidence


def repaired_definition(temp, repair_index, original, old_meta, method, tolerance):
    import cadquery as cq

    from .exchange import match_finished_faces

    if len(original.Faces()) > 128 or len(original.Edges()) > 512:
        raise RepairBlocked("REPAIR_COMPLEXITY_LIMIT", faces=128, edges=512)
    candidate = repair_shape(original, method, tolerance)
    # Persist the measured result in the existing digest-addressed geometry cache.
    compare(original, candidate, tolerance)
    path = temp / f"repair-{repair_index}.brep"
    if not candidate.exportBrep(str(path)):
        raise RepairBlocked("REPAIRED_BREP_WRITE_FAILED")
    source_id = install(path, publish_review=False)
    library = home(source_id) / "library"
    definitions = json.loads((library / "tree.json").read_text())["definitions"]
    if len(definitions) != 1:
        raise RepairBlocked("REPAIR_CHANGED_BODY_COUNT", bodies=len(definitions))
    library_ref, metadata = next(iter(definitions.items()))
    if not metadata["triangles"]:
        raise RepairBlocked("REPAIRED_SOLID_HAS_NO_VIEW_MESH")
    persisted = library / f"{library_ref}.bin"
    fixed = cq.Shape.importBin(str(persisted))
    result = compare(original, fixed, tolerance)
    colors = old_meta.get("face_rgba", {})
    try:
        mapping = match_finished_faces(original, fixed, colors, tolerance)
    except ValueError as exc:
        raise RepairBlocked("AMBIGUOUS_FACE_FINISH", detail=str(exc)) from exc
    meta = metadata | {
        "source": source_id,
        "library_ref": library_ref,
        "library_sha256": sha(persisted),
        "mesh_sha256": sha(library / f"{library_ref}.npz"),
        "rgba": old_meta.get("rgba"),
        **(
            {"face_rgba": {after: colors[before] for before, after in mapping.items()}}
            if mapping
            else {}
        ),
    }
    result["metadata"] = {
        "body_finish_retained": meta["rgba"] is not None,
        "face_finish_map": mapping,
    }
    return meta, result


def blocked_report(directory, manifest, report):
    with TemporaryDirectory(dir=directory) as temp:
        folder = Path(temp)
        save(folder, "repair-report.json", report)
        result = publish_files(
            folder, manifest | {"variant": "cad-heal-report", "status": "repair_blocked"}
        )
    return result


def heal_revision(request: HealCAD):
    from OCP.Standard import Standard_Failure

    from .exchange import placement
    from .solids import extents

    tree = installed(request.source) if request.source else revision(request.base)[1]
    rows = tree["instances"]
    definitions = tree["definitions"]
    by_id = {row["id"]: row for row in rows}
    if missing := sorted(set(request.targets) - by_id.keys()):
        raise Missing(f"Unknown exact CAD occurrence IDs: {missing}")
    requested = set(request.targets)
    references = {by_id[identifier]["ref"] for identifier in requested}
    selected = defaultdict(list)
    for row in rows:
        if row["id"] in requested or (
            request.scope == "shared_definition" and row["ref"] in references
        ):
            selected[row["ref"]].append(row)
    _, _, original_shape = shape_library(definitions)
    directory = outputs() / "v2"
    directory.mkdir(exist_ok=True, parents=True)
    results = []
    replacements = {}
    with TemporaryDirectory(dir=directory) as working:
        temp = Path(working)
        for index, (ref, affected) in enumerate(selected.items()):
            record = {"original_definition": ref, "occurrences": [row["id"] for row in affected]}
            try:
                meta, result = repaired_definition(
                    temp,
                    index,
                    original_shape(ref),
                    definitions[ref],
                    request.method,
                    request.tolerance_mm,
                )
                replacements[ref] = meta
                record.update(result, status="candidate", repaired_body_sha256=meta["source"])
            except RepairBlocked as exc:
                record.update(status="blocked", **exc.report)
            except Standard_Failure as exc:
                record.update(status="blocked", code="KERNEL_REPAIR_FAILED", detail=str(exc)[:240])
            results.append(record)
    affected_ids = {row["id"] for batch in selected.values() for row in batch}
    report = {
        "request": request.model_dump(),
        "source": tree["source"],
        "base": request.base,
        "placement_policy": "Occurrence names, IDs, transforms and group paths retained",
        "boundary_test": "Bidirectional exact distances at vertices and three samples per edge",
        "results": results,
    }
    summary = {
        "occurrences": len(rows),
        "groups": len(tree["groups"]),
        "healing": {
            "method": request.method,
            "selected_occurrences": len(affected_ids),
            "candidate_definitions": len(replacements),
            "blocked_definitions": len(selected) - len(replacements),
        },
    }
    manifest = {"source": tree["source"], "base": request.base, "summary": summary}
    if len(replacements) != len(selected):
        return blocked_report(directory, manifest, report)

    for ref, meta in replacements.items():
        # The replacement ID includes the original definition so identical geometry with
        # different finishes can remain separate in the assembly.
        new_ref = f"healed:{digest([meta['source'], ref])}"
        definitions[new_ref] = meta
        for row in selected[ref]:
            row["ref"] = new_ref
    active = {row["ref"] for row in rows}
    tree["definitions"] = definitions = {
        ref: meta for ref, meta in definitions.items() if ref in active
    }
    libraries, shapes, shape = shape_library(definitions)
    for row in rows:
        local = shape(row["ref"])
        if row["id"] in affected_ids:
            row["bounds"] = list(extents(local.moved(placement(row["matrix"]))))
    summary.update(
        invalid_ids=[row["id"] for row in rows if not definitions[row["ref"]]["valid"]],
        unmeshed_ids=[row["id"] for row in rows if not definitions[row["ref"]]["triangles"]],
        fit=check_interference(rows, affected_ids, definitions, shape),
    )
    try:
        return publish_revision(
            tree,
            request.base,
            summary,
            libraries,
            shapes,
            profile="ap242",
            documents={"repair-report.json": report},
            healed=affected_ids,
        )
    except ValueError as exc:
        report["readback_blocker"] = str(exc)
        return blocked_report(
            directory, manifest | {"summary": summary | {"readback_blocked": True}}, report
        )
