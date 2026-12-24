"""Independent dimensional and pose diagnostics plus local viewer geometry. Never called by solver."""

import base64
import gzip
import json
import sys
from pathlib import Path

import cadquery as cq
import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist

from mccad.solids import collisions, extents, location


def read(p):
    return json.loads(p.read_text())


def load(p):
    return cq.Compound.makeCompound(cq.importers.importStep(str(p)).vals())


def place(shape, T):
    return shape.moved(location({"rotation": T[:3, :3].tolist(), "origin": T[:3, 3].tolist()}))


def export_mesh(shapes, center, rot, offset):
    # Interleaved by component for consistent colors, in physical mm.
    chunks = []
    for name, shape in shapes.items():
        v, t = shape.tessellate(0.11, 0.19)
        if not t:
            continue
        v = (np.array([p.toTuple() for p in v]) - center) @ rot.T + offset
        idx = np.array(t, dtype=np.uint32)
        buf = (
            np.array([len(v), idx.size], dtype="<u4").tobytes()
            + np.asarray(v, dtype="<f4").tobytes()
            + idx.astype("<u4").tobytes()
        )
        chunks.append(
            {
                "name": name,
                "mesh": base64.b64encode(gzip.compress(buf, compresslevel=3, mtime=0)).decode(),
            }
        )
    return chunks


def match_centers(ref, cand, rotate, csub, cref):
    def points(items, keys):
        return np.array([items[name].Center().toTuple() for name in keys]).reshape(-1, 3)

    out = []
    for pid in sorted({n.split("_i")[0] for n in ref}):
        a = [n for n in ref if n.startswith(pid + "_i")]
        b = [n for n in cand if n.startswith(pid + "_i")]
        dist = cdist(points(ref, a), (points(cand, b) - csub) @ rotate.T + cref)
        rows, cols = linear_sum_assignment(dist)
        for i, j in zip(rows, cols):
            out.append({"ref": a[i], "model": b[j], "mm": round(float(dist[i, j]), 4)})
    return sorted(out, key=lambda r: -r["mm"])


def summarize(shapes, asm):
    shape = cq.Compound.makeCompound(list(shapes.values()))
    box = np.array(extents(shape)).reshape(2, 3)
    info = {
        "dims": (box[1] - box[0]).round(4).tolist(),
        "mm3": round(shape.Volume(), 4),
        "solids": len(shape.Solids()),
        "faces": len(shape.Faces()),
        "valid": shape.isValid(),
    }
    if asm:
        info["instances"] = len(shapes)
        try:
            hits = collisions(shapes)
            info["overlaps"] = [
                {"a": r["a"], "b": r["b"], "mm3": round(r["volume_mm3"], 4)}
                for r in sorted(hits, key=lambda h: -h["volume_mm3"])
                if r["volume_mm3"] > 0.01
            ]
        except (RuntimeError, ValueError, ArithmeticError) as e:
            info["overlap_error"] = str(e)
    else:
        from mccad.brief_worker import through_bores

        info["bores"] = {a: through_bores(shape, a) for a in "xyz"}
    return box.mean(axis=0), info


def assembly(folder, reference):
    if reference:
        path = folder / "input/step_files"
        items = read(folder / "gt/instances.json")["instances"]
    else:
        path = folder / "submission/parts"
        items = read(folder / "submission/assembly/instances.json")
    parts = {}
    for k in {inst["part_id"] for inst in items}:
        file = path / f"{k}.step"
        if reference and not file.exists():
            file = folder / "gt/parts" / f"{k}.step"
        parts[k] = load(file)
    counts = {}
    ret = {}
    for inst in items:
        pid = inst["part_id"]
        counts[pid] = counts.get(pid, 0) + 1
        ret[pid + "_i" + str(counts[pid])] = place(
            parts[pid], np.array(inst.get("T", inst.get("transform")), float)
        )
    return ret


def process(case, run, arms=("stock", "outpace")):
    asm = (case / "input/bom.json").exists()
    ref = assembly(case, True) if asm else {"Body": load(case / "gt/gt.step")}
    (run / "reference").mkdir(parents=True, exist_ok=True)
    if (case.parents[1] / "CANARY.txt").exists():
        (run / "reference" / "CANARY.txt").write_bytes(
            (case.parents[1] / "CANARY.txt").read_bytes()
        )
    for arm in ("reference", *arms):
        folder = run / arm
        if (folder / "geometry.json").exists():
            continue
        if arm != "reference" and not (folder / "evaluation/grade.json").exists():
            continue
        if arm == "reference":
            c, info = summarize(ref, asm)
            info["center"] = c.tolist()
            meshes = export_mesh(ref, c, np.eye(3), np.zeros(3))
        else:
            meta = read(folder / "result.json")
            if not meta["answer"]:
                continue
            grade = read(folder / "evaluation/grade.json")
            artifact = folder / meta["answer"]
            cand = assembly(artifact, False) if asm else {"Body": load(artifact / "final.step")}
            c, info = summarize(cand, asm)
            ref_data = read(run / "reference" / "geometry.json")
            shift = np.zeros(3)
            R = np.array(grade.get("rotation", np.eye(3)))
            if asm:
                v = grade["asm_v1_detail"]
                R = np.array(v["alignment"]["R"])
                c = np.array(v["frame"]["centre_submission"])
                cref = np.array(v["frame"]["centre_reference"])
                shift = cref - ref_data["center"]
                info["offsets"] = match_centers(ref, cand, R, c, cref)
                info["by_type"] = [
                    (x["part_id"], x["score"]) for x in v["per_type"] if x["included"]
                ]
                supplied = case / "input/step_files"
                info["same_files"] = all(
                    (supplied / p.name).read_bytes() == p.read_bytes()
                    for p in (artifact / "submission/parts").glob("*.step")
                    if (supplied / p.name).is_file()
                )
            info["rot"] = R.tolist()
            info["aligned_dims"] = (np.abs(R) @ info["dims"]).round(4).tolist()
            info["volume_error"] = round((info["mm3"] / ref_data["mm3"] - 1) * 100, 4)
            meshes = export_mesh(cand, c, R, shift)
        (folder / "mesh.json").write_text(json.dumps(meshes, separators=(",", ":")))
        (folder / "geometry.json").write_text(json.dumps(info, indent=2))
        print(run.name, arm, info["dims"], len(info.get("overlaps", [])), flush=True)


if __name__ == "__main__":
    for name in sys.argv[1:]:
        task, c = name.split("-")
        process(Path("public") / ("task" + task[1]) / "cases" / c, Path("runs") / name)
