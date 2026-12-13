"""Inspect kernel validity by exact definition and occurrence."""

from collections import defaultdict

from .packages import sha

KINDS = ("VERTEX", "EDGE", "WIRE", "FACE", "SHELL", "SOLID", "COMPSOLID", "COMPOUND")


def status_names(statuses):
    from OCP.BRepCheck import BRepCheck_ListOfStatus

    copied = BRepCheck_ListOfStatus()
    copied.Assign(statuses)
    names = set()
    for _ in range(copied.Extent()):
        status = copied.First()
        if status.value:
            names.add(status.name.removeprefix("BRepCheck_"))
        copied.RemoveFirst()
    return sorted(names)


def diagnose(shape):
    """Use OCCT's local and contextual checks without changing the shape."""
    from OCP import TopAbs
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape

    wrapped = shape.wrapped
    analyzer = BRepCheck_Analyzer(wrapped)
    valid = analyzer.IsValid()
    tolerance = ShapeAnalysis_ShapeTolerance()
    result = {
        "kind": shape.ShapeType(),
        "valid": valid,
        "vertices": len(shape.Vertices()),
        "edges": len(shape.Edges()),
        "faces": len(shape.Faces()),
        "solids": len(shape.Solids()),
        "volume_mm3": shape.Volume() if shape.ShapeType() == "Solid" else None,
        "max_tolerance_mm": tolerance.Tolerance(wrapped, 1),
        "defects": [],
    }
    if valid:
        return result

    indexed = {}
    for kind in KINDS:
        index = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(wrapped, getattr(TopAbs, "TopAbs_" + kind), index)
        indexed[kind] = index
    for kind, index in indexed.items():
        for number in range(1, index.Extent() + 1):
            item = index.FindKey(number)
            record = analyzer.Result(item)
            if record is None:
                continue
            local = status_names(record.Status())
            if local:
                result["defects"].append({"kind": kind, "index": number, "status": local})
            record.InitContextIterator()
            while record.MoreShapeInContext():
                context = record.ContextualShape()
                context_kind = context.ShapeType().name.removeprefix("TopAbs_")
                errors = status_names(record.StatusOnShape(context))
                if errors:
                    result["defects"].append(
                        {
                            "kind": kind,
                            "index": number,
                            "context_kind": context_kind,
                            "context_index": indexed[context_kind].FindIndex(context),
                            "status": errors,
                        }
                    )
                record.NextShapeInContext()
    return result


def report(cache, tree):
    import cadquery as cq

    by_definition = defaultdict(list)
    for row in tree["instances"]:
        by_definition[row["ref"]].append(row["id"])
    defects = []
    excluded = []
    for ref, placements in by_definition.items():
        meta = tree["definitions"][ref]
        if meta["valid"] and meta["kind"] == "Solid":
            continue
        file = cache / (ref + ".bin")
        result = diagnose(cq.Shape.importBin(str(file)))
        if result["valid"] != meta["valid"]:
            raise ValueError(f"cached and live geometry validity disagree at {ref}")
        disposition = "exclude_invalid" if not result["valid"] else "exclude_non_solid"
        excluded.extend(placements)
        defects.append(
            dict(
                definition=ref,
                instances=placements,
                bin_sha256=sha(file),
                disposition=disposition,
                **result,
            )
        )
    return {
        "source": tree["source"],
        "scope": "Local OpenCascade definition checks. Context indices are 1-based topology indices within this BREP.",
        "definitions": defects,
        "invalid_placements": sum(len(r["instances"]) for r in defects if not r["valid"]),
        "ineligible_for_solid_mass_or_collision_signoff": sorted(excluded),
    }
