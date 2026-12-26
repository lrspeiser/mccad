"""Portable, indexed geometry derived from STEP. Verify each placed mesh against its body."""

import json
import struct

import numpy as np

from .packages import save, sha


def summary(cache, data):
    defs = data["definitions"]
    vertices = {}
    delta = {}
    counts = {}
    for p in data["instances"]:
        k = p["ref"]
        name = p["names"][1] if len(p["names"]) > 1 else p["names"][0]
        counts[name] = counts.get(name, 0) + 1
        if not defs[k]["triangles"]:
            continue
        if k not in vertices:
            with np.load(cache / (k + ".npz")) as z:
                vertices[k] = z["v"]
                f = z["f"]
                if (
                    not np.isfinite(vertices[k]).all()
                    or f.min() < 0
                    or f.max() >= len(vertices[k])
                    or len(f) != defs[k]["triangles"]
                ):
                    raise ValueError("missing or unusable tessellation")
        m = np.array(p["matrix"])
        v = vertices[k] @ m[:3, :3].T + m[:3, 3]
        delta[p["id"]] = float(abs(np.r_[v.min(axis=0), v.max(axis=0)] - p["bounds"]).max())
    rows = data["instances"]
    return {
        "source": data["source"],
        "occurrences": len(rows),
        "empty_products": data.get("empty_products", []),
        "unique_bodies": len(defs),
        "triangles_placed": sum(defs[p["ref"]]["triangles"] for p in rows),
        "invalid_unique": sum(not d["valid"] for d in defs.values()),
        "invalid_occurrences": [p["id"] for p in rows if not defs[p["ref"]]["valid"]],
        "non_solids": [p["id"] for p in rows if defs[p["ref"]]["kind"] != "Solid"],
        "default_color_unique": sum(not d["rgba"] for d in defs.values()),
        "unmeshed_occurrences": [p["id"] for p in rows if p["id"] not in delta],
        "max_mesh_bounds_error_mm": max(delta.values(), default=None),
        "groups": counts,
        "limits": "Axis bounds check only. Display uses available body and per-face colors plus a fallback finish. Unmeshed occurrences remain in STEP. Solid validity is independent of display.",
    }


def glb(cache, data, out, delta=None, libraries=None):
    """Write shared meshes in mm under a single transform to metres and Y up."""
    binary = bytearray()
    doc = {
        "asset": {"version": "2.0", "generator": "Outpace"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [
            {
                "name": "STEP mm to glTF m",
                "matrix": [0.001, 0, 0, 0, 0, 0, -0.001, 0, 0, 0.001, 0, 0, 0, 0, 0, 1],
                "children": [],
            }
        ],
        "bufferViews": [],
        "accessors": [],
        "meshes": [],
        "materials": [],
    }

    def accessor(a, xyz):
        view = len(doc["bufferViews"])
        doc["bufferViews"].append(
            {
                "buffer": 0,
                "byteOffset": len(binary),
                "byteLength": a.nbytes,
                "target": 34962 if xyz else 34963,
            }
        )
        acc = {
            "bufferView": view,
            "componentType": 5126 if xyz else 5125,
            "count": len(a) if xyz else a.size,
            "type": "VEC3" if xyz else "SCALAR",
        }
        if xyz:
            acc.update(min=a.min(axis=0).tolist(), max=a.max(axis=0).tolist())
        doc["accessors"].append(acc)
        binary.extend(a.tobytes())
        return view

    materials = {}

    def material(color):
        key = tuple(color)
        if key not in materials:
            materials[key] = len(doc["materials"])
            doc["materials"].append(
                {
                    "pbrMetallicRoughness": {
                        "baseColorFactor": color,
                        "metallicFactor": 0.3,
                        "roughnessFactor": 0.5,
                    },
                    "doubleSided": True,
                    "alphaMode": "BLEND" if color[3] < 1 else "OPAQUE",
                }
            )
        return materials[key]

    seen = {}
    for p in data["instances"]:
        k = p["ref"]
        meta = data["definitions"][k]
        if not meta["triangles"]:
            continue
        if k not in seen:
            seen[k] = len(seen)
            folder = (
                libraries[meta["source"]]
                if libraries is not None
                else (delta if k.startswith("added-") else cache)
            )
            mesh_path = folder / (meta.get("library_ref", k) + ".npz")
            if meta.get("mesh_sha256") and sha(mesh_path) != meta["mesh_sha256"]:
                raise ValueError("Repaired mesh cache no longer matches its signed revision")
            with np.load(mesh_path) as f:
                vertices = accessor(f["v"].astype("<f4"), True)
                triangles = f["f"].astype("<u4")
                fallback = meta["rgba"] or [0.35, 0.42, 0.49, 1]
                finish = meta.get("face_rgba", {})
                groups = {}
                if finish and "face" in f:
                    face_ids = f["face"]
                    for face in np.unique(face_ids):
                        color = finish.get(str(face), fallback)
                        groups.setdefault(material(color), []).append(triangles[face_ids == face])
                else:
                    groups[material(fallback)] = [triangles]
                primitives = [
                    {
                        "attributes": {"POSITION": vertices},
                        "indices": accessor(np.concatenate(faces), False),
                        "material": mat,
                    }
                    for mat, faces in groups.items()
                ]
            doc["meshes"].append({"primitives": primitives})
        doc["nodes"][0]["children"].append(len(doc["nodes"]))
        doc["nodes"].append(
            {
                "name": p["id"] + " " + p["names"][-1],
                "matrix": np.array(p["matrix"]).T.flatten().tolist(),
                "mesh": seen[k],
                "extras": {"path": p["names"]},
            }
        )
    doc["buffers"] = [{"byteLength": len(binary)}]
    raw = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()
    raw += b" " * (-len(raw) % 4)
    with out.open("wb") as f:
        f.write(
            struct.pack("<4sIIII", b"glTF", 2, 28 + len(raw) + len(binary), len(raw), 0x4E4F534A)
        )
        f.write(raw)
        f.write(struct.pack("<II", len(binary), 0x004E4942))
        f.write(binary)
    with out.open("rb") as f:
        magic, version, length, offset, _tag = struct.unpack("<4sIIII", f.read(20))
        actual = json.loads(f.read(offset))
        if (
            magic != b"glTF"
            or version != 2
            or length != out.stat().st_size
            or len(actual["nodes"])
            != 1 + sum(bool(data["definitions"][p["ref"]]["triangles"]) for p in data["instances"])
        ):
            raise ValueError("glTF verification failed")


def export(cache, root, data, variant):
    metrics = summary(cache, data)
    save(root, "source-check.json", metrics)
    if variant:
        changes = json.loads((root / "changes.json").read_text())
        removed = {p["id"] for p in changes["suppressed"]} | {changes["changed_wall"]}
        new = json.loads((root / "delta.json").read_text())
        trimmed = {
            "definitions": data["definitions"] | new["definitions"],
            "groups": data.get("groups", {}),
            "instances": [i for i in data["instances"] if i["id"] not in removed]
            + new["instances"],
        }
        glb(cache, trimmed, root / "single.glb", root)
        save(root, "single-tree.json", trimmed)
        metrics["variant"] = {
            "occurrences": len(trimmed["instances"]),
            "fit": changes["fit"],
            "status": "concept",
        }
    else:
        save(root, "tree.json", data)
        glb(cache, data, root / "original.glb")
    return metrics
