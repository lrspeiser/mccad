"""Preserve the STEP product tree and tessellate each unique body once (millimetres)."""

import os
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

import cadquery as cq
import numpy as np
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.IFSelect import IFSelect_RetDone
from OCP.Quantity import Quantity_ColorRGBA
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TCollection import TCollection_ExtendedString as Str
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label, TDF_LabelSequence
from OCP.TDocStd import TDocStd_Document
from OCP.XCAFDoc import XCAFDoc_ColorType
from OCP.XCAFDoc import XCAFDoc_DocumentTool as D
from OCP.XCAFDoc import XCAFDoc_ShapeTool as S

from .packages import save, sha
from .solids import extents
from .study import digest


def label(node):
    n = TDataStd_Name()
    if node.FindAttribute(TDataStd_Name.GetID_s(), n):
        value = n.Get()
        return value.ToExtString()
    return ""


def color(colors, shape):
    c = Quantity_ColorRGBA()
    for layer in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen):
        if colors.GetColor(shape.wrapped, layer, c):
            rgb = c.GetRGB()
            return [rgb.Red(), rgb.Green(), rgb.Blue(), c.Alpha()]
    return None


def match_finished_faces(before, after, finishes, tolerance_mm):
    """Map a finish only when one face matches its type, bounds and area."""
    if not finishes:
        return {}
    incoming = before.Faces()
    candidates = [(face.geomType(), extents(face), face.Area()) for face in after.Faces()]
    mapping = {}
    for original in finishes:
        face = incoming[int(original)]
        kind, bounds, area = face.geomType(), extents(face), face.Area()
        matches = [
            str(index)
            for index, (other_kind, other_bounds, other_area) in enumerate(candidates)
            if kind == other_kind
            and max(abs(a - b) for a, b in zip(bounds, other_bounds, strict=True)) <= tolerance_mm
            and abs(area - other_area) <= 0.001 * max(area, 1.0)
        ]
        if len(matches) != 1 or matches[0] in mapping.values():
            raise ValueError(f"Face finish {original} has no unique geometric match")
        mapping[original] = matches[0]
    return mapping


UNIT_NAMES = {
    "millimetre": "mm",
    "millimeter": "mm",
    "mm": "mm",
    "centimetre": "cm",
    "centimeter": "cm",
    "cm": "cm",
    "metre": "m",
    "meter": "m",
    "m": "m",
    "micrometre": "um",
    "micrometer": "um",
    "micron": "um",
    "um": "um",
    "inch": "in",
    "in": "in",
    "foot": "ft",
    "ft": "ft",
}


def reader_for(path):
    if path.suffix.lower() == ".iges":
        from OCP.IGESCAFControl import IGESCAFControl_Reader

        reader = IGESCAFControl_Reader()
    else:
        reader = STEPCAFControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise ValueError(f"CAD reader could not load {path.suffix}")
    return reader


def declared_units(path, reader):
    if path.suffix == ".iges":
        name = reader.IGESModel().GlobalSection().UnitName()
        return [name.ToCString()] if name is not None else []
    from OCP.TColStd import TColStd_SequenceOfAsciiString

    lengths = TColStd_SequenceOfAsciiString()
    reader.Reader().FileUnits(
        lengths, TColStd_SequenceOfAsciiString(), TColStd_SequenceOfAsciiString()
    )
    return [lengths.Value(i).ToCString() for i in range(1, lengths.Length() + 1)]


def source_info(path, reader=None):
    kind = path.suffix[1:]
    if kind == "brep":
        return {
            "format": kind,
            "geometry_unit": "mm",
            "source_units": [],
            "unit_basis": "assumed_mm",
        }
    raw = declared_units(path, reader if reader is not None else reader_for(path))
    units = sorted({UNIT_NAMES.get(unit.strip().lower(), unit) for unit in raw})
    return {
        "format": kind,
        "geometry_unit": "mm",
        "source_units": units,
        "unit_labels": sorted(set(raw)),
        "unit_basis": "embedded" if units else "unknown",
    }


def read(path, info=None):
    doc = TDocStd_Document(Str("BinXCAF"))
    reader = reader_for(path)
    if info is not None:
        if path.suffix == ".iges":
            model = reader.IGESModel()
            if any(model.Entity(i).TypeNumber() == 416 for i in range(1, model.NbEntities() + 1)):
                raise ValueError(
                    "This IGES references external documents. Export a self-contained IGES file."
                )
        else:
            from OCP.STEPConstruct import STEPConstruct_ExternRefs

            external = STEPConstruct_ExternRefs(reader.Reader().WS())
            if external.LoadExternRefs() and external.NbExternRefs():
                raise ValueError(
                    "This STEP references external documents. Export a self-contained STEP assembly."
                )
        info.update(source_info(path, reader))
    D.SetLengthUnit_s(doc, 0.001)
    if not reader.Transfer(doc):
        raise ValueError(f"CAD transfer failed for {path.suffix}")
    return doc


def components(doc, groups=None):
    tool = D.ShapeTool_s(doc.Main())
    roots = TDF_LabelSequence()
    tool.GetFreeShapes(roots)
    if not roots.Length():
        raise ValueError("STEP contains no root")

    def visit(node, key, loc, names, stack):
        if len(stack) > 64:
            raise ValueError("assembly nesting limit")
        name = label(node)
        loc = loc * cq.Location(S.GetLocation_s(node))
        if S.IsReference_s(node):
            ref = TDF_Label()
            if not S.GetReferredShape_s(node, ref):
                raise ValueError("broken reference")
            node = ref
            if name.startswith("=>[") or not name or (name.isdecimal() and label(node)):
                name = label(node)
        definition = node.Tag()
        if definition in stack:
            raise ValueError("cyclic assembly")
        names = [*names, name or f"component-{definition}"]
        seq = TDF_LabelSequence()
        S.GetComponents_s(node, seq)
        if seq.Length():
            if groups is not None:
                groups[key] = {"name": names[-1], "matrix": transform(loc)}
            for i in range(1, seq.Length() + 1):
                yield from visit(seq.Value(i), key + "." + str(i), loc, names, stack + [definition])
        else:
            obj = cq.Shape.cast(S.GetShape_s(node)).located(cq.Location())
            yield key, definition, names, loc, obj

    for i in range(1, roots.Length() + 1):
        yield from visit(roots.Value(i), str(i), cq.Location(), [], [])


def transform(loc):
    tr = loc.wrapped.Transformation()
    return [[tr.Value(i, j) for j in range(1, 5)] for i in range(1, 4)] + [[0, 0, 0, 1]]


def placement(matrix):
    from OCP.gp import gp_Trsf

    tr = gp_Trsf()
    tr.SetValues(*[v for row in matrix[:3] for v in row])
    return cq.Location(tr)


def bodies(obj):
    solids = obj.Solids()
    if not solids:
        return [obj]

    # Preserve disconnected shells, faces and curves beside the solids. Keep
    # solid indices stable for cached studies that already refer to them.
    def free_shapes(part):
        if part.ShapeType() == "Compound":
            from OCP.TopoDS import TopoDS_Iterator

            children = TopoDS_Iterator(part.wrapped)
            while children.More():
                yield from free_shapes(cq.Shape.cast(children.Value()))
                children.Next()
        elif not part.Solids():
            yield part

    return solids + list(free_shapes(obj))


def collect(doc, root, groups=None, *, empty=None):
    return collect_rows(components(doc, groups), root, D.ColorTool_s(doc.Main()), empty=empty)


def collect_brep(path, root):
    obj = cq.Shape.importBrep(str(path))
    if obj.wrapped.IsNull():
        raise ValueError("OpenCascade could not read the BREP source")
    return collect_rows([("1", 1, ["BREP part"], cq.Location(), obj)], root)


def collect_rows(rows, root, colors=None, *, empty=None):
    occ = []
    defs = {}
    by_definition = {}
    for key, d, names, loc, obj in rows:
        if d not in by_definition:
            by_definition[d] = bodies(obj)
        for i, body in enumerate(by_definition[d]):
            # A STEP product can refer to an empty compound (e.g. a suppressed part).
            # Preserve its address as metadata. Never assign a box or drop real surfaces.
            if (
                body.ShapeType() == "Compound"
                and not body.Vertices()
                and not body.Edges()
                and not body.Faces()
                and not body.Solids()
            ):
                if empty is None:
                    raise ValueError(f"Empty STEP product {key}:{i}")
                empty.append({"id": f"{key}:{i}", "names": names, "matrix": transform(loc)})
                continue
            ref = f"{d}_{i}"
            if ref not in defs:
                kind = body.ShapeType()
                defs[ref] = {"kind": kind, "rgba": color(colors, body) if colors else None}
                if colors:
                    finishes = {
                        str(i): value
                        for i, face in enumerate(body.Faces())
                        if (value := color(colors, face))
                    }
                    if finishes:
                        defs[ref]["face_rgba"] = finishes
                body.exportBin(str(root / (ref + ".bin")))
            occ.append(
                {
                    "id": key + ":" + str(i),
                    "ref": ref,
                    "names": names,
                    "matrix": transform(loc),
                    "bounds": list(extents(body.moved(loc))),
                }
            )
            if len(occ) > 100000:
                raise ValueError("occurrence limit")
    if not occ:
        raise ValueError("No geometric components in the source")
    save(root, "tree.json", {"definitions": defs, "instances": occ})
    return defs, occ


def mesh(root, ref, body, *, deflection=0.14, angle=0.27):
    if not body.Faces():
        return 0
    mesher = BRepMesh_IncrementalMesh(body.wrapped, deflection, False, angle, True)
    if not mesher.IsDone():
        raise ValueError(f"cannot mesh {ref}")
    v, t = body.tessellate(deflection, angle)
    if not t:
        return 0
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location

    face_indices = []
    for i, face in enumerate(body.Faces()):
        triangle = BRep_Tool.Triangulation_s(face.wrapped, TopLoc_Location())
        if triangle is not None:
            face_indices.extend([i] * triangle.NbTriangles())
    if len(face_indices) != len(t):
        raise ValueError(f"face mesh assignment failed for {ref}")
    np.savez(
        root / (ref + ".npz"),
        v=np.array([x.toTuple() for x in v], dtype=np.float32),
        f=np.array(t, dtype=np.int32),
        face=np.array(face_indices, dtype=np.int32),
    )
    return len(t)


def audit_body(entry):
    root, k = entry
    obj = cq.Shape.importBin(str(root / (k + ".bin")))
    data = {
        "kind": obj.ShapeType(),
        "bounds_mm": [round(float(v), 4) for v in extents(obj)],
        "faces": sorted((f.geomType(), round(f.Area(), 4)) for f in obj.Faces()),
        "edges": sorted((e.geomType(), round(e.Length(), 4)) for e in obj.Edges()),
    }
    return k, {
        "valid": obj.isValid(),
        "triangles": mesh(root, k, obj),
        "geometry_signature": digest(data),
    }


def audit(root, defs, occ):
    # Each process opens its own immutable BREP and writes only its own mesh.
    # Preserve the original definition order and propagate failures before publication.
    workers = max(1, min(int(os.getenv("MCCAD_IMPORT_WORKERS", "1")), 8, len(defs)))
    entries = [(root, k) for k in defs]

    def collect_results(results):
        for j, (k, props) in enumerate(results):
            defs[k].update(props)
            if j % 80 == 0:
                print("body", j, len(defs), flush=True)

    if workers > 1:
        entries.sort(key=lambda item: -(root / (item[1] + ".bin")).stat().st_size)
        with ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn")) as pool:
            collect_results(pool.map(audit_body, entries))
    else:
        collect_results(map(audit_body, entries))
    save(root, "tree.json", {"definitions": defs, "instances": occ})


def review_color(name):
    if name.startswith("window"):
        return [0.45, 0.66, 0.76, 0.35]
    if name in ("gate", "drive", "idler"):
        return [1.0, 0.42, 0.035, 1.0]
    if name == "belt":
        return [0.026, 0.085, 0.13, 1.0]
    return [0.02, 0.44, 0.43, 1.0]


def verify_step(path, expected):
    import time

    start = time.perf_counter()
    obj = cq.importers.importStep(str(path)).val()
    solids = obj.Solids()
    if len(solids) != len(expected):
        raise ValueError(f"expected {len(expected)} solids, read {len(solids)}")
    # One-to-one bound matching. Take the closest remaining box for each body.
    boxes = np.array(expected)
    errors = []
    invalid = []
    indices = []
    for j, s in enumerate(solids):
        bb = extents(s)
        e = np.abs(boxes - bb).max(axis=1)
        i = e.argmin()
        errors.append(float(e[i]))
        boxes[i] = np.inf
        if not s.isValid():
            invalid.append(j)
            indices.append(int(i))
    return {
        "solids": len(solids),
        "invalid": invalid,
        "matched_indices": indices,
        "max_difference_mm": max(errors),
        "time_s": time.perf_counter() - start,
        "sha256": sha(path),
    }
