"""Write instanced XDE and verify geometry by occurrence identity."""

import re
import time

import cadquery as cq
import numpy as np
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.Quantity import Quantity_ColorRGBA
from OCP.STEPCAFControl import STEPCAFControl_Writer
from OCP.TCollection import TCollection_ExtendedString as Str
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.XCAFDoc import XCAFDoc_ColorType
from OCP.XCAFDoc import XCAFDoc_DocumentTool as D

from .exchange import color, components, match_finished_faces, placement, read, transform
from .packages import sha
from .solids import extents

IDENTITY = transform(cq.Location())


def groups_for(tree):
    """Supply identity frames for assemblies cached before group frames were recorded."""
    groups = dict(tree.get("groups", {}))
    for row in tree["instances"]:
        if "parent" in row:
            parent = row["parent"]
            if parent and parent not in groups:
                groups[parent] = {"name": row["names"][-2], "matrix": IDENTITY}
            continue
        keys = row["id"].split(":", 1)[0].split(".")[:-1]
        for i in range(len(keys)):
            group = ".".join(keys[: i + 1])
            groups.setdefault(group, {"name": row["names"][i], "matrix": IDENTITY})
    return groups


def parent_id(row):
    return row.get("parent", row["id"].split(":", 1)[0].rpartition(".")[0])


def named(label, name):
    TDataStd_Name.Set_s(label, Str(name, True))


def step_face_finishes(body, definition):
    finishes = definition.get("face_rgba", {})
    fallback = definition.get("rgba")
    # XDE can reopen a disconnected shell as a compound with no body color.
    # Apply the effective body finish at its faces while keeping overrides.
    if fallback is not None and body.ShapeType() in {"Shell", "Compound"}:
        return {str(i): finishes.get(str(i), fallback) for i, _ in enumerate(body.Faces())}
    return finishes


def write_instances(path, rows, definitions, shapes, groups, *, profile=None):
    doc = TDocStd_Document(Str("BinXCAF"))
    D.SetLengthUnit_s(doc, 0.001)
    shape_tool = D.ShapeTool_s(doc.Main())
    colors = D.ColorTool_s(doc.Main())
    root = shape_tool.NewShape()
    named(root, "Outpace assembly")
    containers = {"": (root, cq.Location())}
    parts = {}

    def container(key):
        if key not in containers:
            group = groups[key]
            world = placement(group["matrix"])
            parent, frame = container(key.rpartition(".")[0])
            node = shape_tool.NewShape()
            named(node, group["name"])
            instance = shape_tool.AddComponent(parent, node, (frame.inverse * world).wrapped)
            named(instance, group["name"])
            containers[key] = (node, world)
        return containers[key]

    for row in rows:
        ref = row["ref"]
        title = row["names"][-1]
        if ref not in parts:
            body = shapes[ref]
            definition = definitions[ref]
            part = shape_tool.AddShape(body.wrapped, False, False)
            named(part, title)
            if value := definition.get("rgba"):
                colors.SetColor(
                    part, Quantity_ColorRGBA(*value), XCAFDoc_ColorType.XCAFDoc_ColorGen
                )
            faces = body.Faces()
            for index, value in step_face_finishes(body, definition).items():
                subshape = shape_tool.AddSubShape(part, faces[int(index)].wrapped)
                if subshape.IsNull():
                    raise ValueError(f"cannot attach finish to face {index} of {ref}")
                colors.SetColor(
                    subshape, Quantity_ColorRGBA(*value), XCAFDoc_ColorType.XCAFDoc_ColorSurf
                )
            parts[ref] = part
        parent, frame = container(parent_id(row))
        local = frame.inverse * placement(row["matrix"])
        instance = shape_tool.AddComponent(parent, parts[ref], local.wrapped)
        named(instance, f"{row['id']} {title}")

    shape_tool.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    option = "write.step.schema"
    previous = Interface_Static.CVal_s(option)
    if profile and not Interface_Static.SetCVal_s(
        option, {"ap242": "AP242DIS", "ap214": "AP214IS"}[profile]
    ):
        raise ValueError(f"STEP writer cannot select {profile}")
    try:
        if not writer.Transfer(doc) or writer.Write(str(path)) != IFSelect_RetDone:
            raise ValueError("STEP assembly export failed")
    finally:
        if profile:
            Interface_Static.SetCVal_s(option, previous)
    if profile and profile == "ap242" and "AP242" not in file_schema(path):
        raise ValueError("STEP writer did not produce an AP242 header")


def file_schema(path):
    with path.open("rb") as stream:
        header = stream.read(65536)
    match = re.search(rb"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", header, re.IGNORECASE)
    if not match:
        raise ValueError("STEP file lacks an identifiable schema header")
    return match[1].decode("ascii")


def verify_instances(path, rows, shapes, groups, *, flat_failures=False, finishes=None):
    """Compare local shape validity and world geometry with the same baseline checks."""
    start = time.perf_counter()
    expected = {row["id"]: row for row in rows}
    before_checks = {}
    after_checks = {}
    volume_checks = {}
    inherited = []
    failures = []
    pose_before = []
    pose_after = []
    topology_changes = []
    wrapper_changes = []
    area_error = curve_error = 0.0
    bounds_error = volume_error = translation_error = rotation_error = 0.0
    solids = 0
    doc = read(path)
    colors = D.ColorTool_s(doc.Main()) if finishes is not None else None
    checked_finishes = set()
    for _, definition, names, world, body in components(doc):
        identifier = names[-1].split(" ", 1)[0]
        row = expected.pop(identifier, None)
        if row is None:
            raise ValueError(f"STEP returned unexpected or duplicate occurrence {names[-1]}")
        group = parent_id(row)
        hierarchy = []
        while group:
            hierarchy.insert(0, groups[group]["name"])
            group = group.rpartition(".")[0]
        if names[1:-1] != hierarchy:
            raise ValueError(f"STEP hierarchy changed for {identifier}")

        original = shapes[row["ref"]]
        before_kind, after_kind = original.ShapeType(), body.ShapeType()
        if before_kind != after_kind:
            pair = {before_kind, after_kind}
            if not (
                pair == {"Face", "Shell"}
                and len(original.Faces()) == len(body.Faces()) == 1
                or pair <= {"Edge", "Wire", "Compound"}
                and not original.Faces()
                and not body.Faces()
                and len(original.Edges()) == len(body.Edges()) == 1
                and len(original.Vertices()) == len(body.Vertices())
            ):
                raise ValueError(
                    f"STEP shape type changed for {identifier}: {before_kind} to {after_kind}"
                )
            wrapper_changes.append({"id": identifier, "before": before_kind, "after": after_kind})
        if row["ref"] not in before_checks:
            before_checks[row["ref"]] = original.isValid()
        before = before_checks[row["ref"]]
        if not before:
            inherited.append(identifier)
        validity_key = (definition, row["ref"])
        if validity_key not in after_checks:
            after_checks[validity_key] = body.isValid()
        after = after_checks[validity_key]
        if not after:
            failures.append(identifier)
        solids += len(body.Solids())
        if colors is not None and validity_key not in checked_finishes:
            expected_finish = finishes[row["ref"]]
            face_finishes = step_face_finishes(original, expected_finish)
            mapping = match_finished_faces(original, body, face_finishes, 0.01)
            reopened_faces = body.Faces()
            swatches = [
                (face_finishes[old], color(colors, reopened_faces[int(new)]))
                for old, new in mapping.items()
            ]
            faces_carry_finish = original.ShapeType() in {"Shell", "Compound"} and bool(
                face_finishes
            )
            if expected_finish.get("rgba") is not None and not faces_carry_finish:
                swatches.append((expected_finish["rgba"], color(colors, body)))
            if any(
                actual is None or not np.allclose(wanted, actual, atol=1e-5, rtol=0)
                for wanted, actual in swatches
            ):
                raise ValueError(f"STEP lost or changed a finish for {identifier}")
            checked_finishes.add(validity_key)

        from_source = placement(row["matrix"])
        actual = body.moved(world)
        bounds_error = max(
            bounds_error, float(np.max(np.abs(np.array(extents(actual)) - row["bounds"])))
        )
        diff = np.abs(np.array(transform(world)) - row["matrix"])
        translation_error = max(translation_error, float(diff[:3, 3].max()))
        rotation_error = max(rotation_error, float(diff[:3, :3].max()))
        if flat_failures:
            if not original.moved(from_source).isValid():
                pose_before.append(identifier)
            if not actual.isValid():
                pose_after.append(identifier)
        if original.ShapeType() == "Solid":
            if validity_key not in volume_checks:
                volume = original.Volume()
                volume_checks[validity_key] = abs(volume - body.Volume()) / max(abs(volume), 1.0)
            volume_error = max(volume_error, volume_checks[validity_key])
        elif original.Faces():
            area = original.Area()
            area_error = max(area_error, abs(area - body.Area()) / max(abs(area), 1.0))
        elif original.Edges():
            before_length = sum(edge.Length() for edge in original.Edges())
            after_length = sum(edge.Length() for edge in body.Edges())
            curve_error = max(
                curve_error, abs(before_length - after_length) / max(before_length, 1.0)
            )
        if (len(original.Faces()), len(original.Edges())) != (len(body.Faces()), len(body.Edges())):
            topology_changes.append(identifier)
    if expected:
        raise ValueError(f"STEP lost {len(expected)} occurrences")
    if (
        bounds_error > 0.01
        or translation_error > 0.01
        or rotation_error > 1e-6
        or volume_error > 1e-3
        or area_error > 1e-3
        or curve_error > 1e-3
    ):
        raise ValueError("STEP changed assembly placement or shape beyond the readback tolerance")
    result = {
        "placements": len(rows),
        "solids": solids,
        "failed_ids": sorted(failures),
        "invalid_retained_source": sorted(inherited),
        "new_invalid_ids": sorted(set(failures) - set(inherited)),
        "topology_count_changes": sorted(topology_changes),
        "wrapper_changes": wrapper_changes,
        "max_difference_mm": bounds_error,
        "max_translation_error_mm": translation_error,
        "max_rotation_matrix_error": rotation_error,
        "max_relative_volume_error": volume_error,
        "max_relative_surface_area_error": area_error,
        "max_relative_curve_length_error": curve_error,
        "time_s": time.perf_counter() - start,
        "sha256": sha(path),
        "file_schema": file_schema(path),
        "status": "review_only",
    }
    if flat_failures:
        result.update(
            placed_invalid_before=sorted(pose_before),
            placed_invalid_after=sorted(pose_after),
            new_placed_invalid=sorted(set(pose_after) - set(pose_before)),
        )
    if colors is not None:
        result["finish_definitions_checked"] = len(checked_finishes)
    return result
