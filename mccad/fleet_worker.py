"""Run exchange and kernel work out of process, including STEP readback."""

import json
import sys
from pathlib import Path

import numpy as np

from .assembly_edit import shape_library
from .packages import save, sha
from .robot_fleet import FleetStudy, align, run


def composed(h, d, shift, lift):
    definitions = {}
    rows = []
    groups = {}
    for key, part, move in (("receiver", h, np.eye(4)), ("transfer", d, np.eye(4))):
        donor = key == "transfer"
        if donor:
            move[:3, 3] = [shift, 0, lift]
        label = part["spec"].id
        groups[key] = {"name": label, "matrix": np.eye(4).tolist()}
        for p in part["donor" if donor else "host"]:
            ref = p["ref"]
            definition = part["tree"]["definitions"][ref]
            definitions[ref] = {k: v for k, v in definition.items() if k != "face_rgba"} | {
                "rgba": [0.065, 0.68, 0.56, 1.0] if donor else [0.39, 0.51, 0.68, 1.0]
            }
            mat = move @ p["matrix"]
            b = (np.array(p["bounds"]).reshape(2, 3) + move[:3, 3]).ravel()
            rows.append(
                p
                | {
                    "id": key + "-" + p["id"],
                    "parent": key,
                    "matrix": mat.tolist(),
                    "bounds": b.tolist(),
                    "names": [label, *p["names"]],
                }
            )
    return rows, definitions, groups


def verify_positions(path, rows):
    from .exchange import components, read, transform

    doc = read(path)
    expected = {p["id"]: p for p in rows}
    maximum = 0.0
    for _, _, names, location, obj in components(doc):
        key = names[-1].split(" ", 1)[0]
        original = expected.pop(key, None)
        if not original or obj.wrapped.IsNull():
            raise ValueError(f"Unexpected or empty STEP component {key}")
        difference = abs(np.asarray(transform(location)) - original["matrix"])
        if difference[:3, :3].max() > 1e-6 or difference[:3, 3].max() > 0.001:
            raise ValueError(f"STEP placement changed for {key}")
        maximum = max(maximum, float(difference[:3, 3].max()))
    if expected:
        raise ValueError(f"STEP lost {len(expected)} occurrences")
    return {
        "verified_poses": len(rows),
        "max_translation_error_mm": maximum,
        "scope": "Read back occurrence identity and rigid placements. Surface fidelity and inherited validity are separate checks.",
    }


def export(root, study, selection, fmt):
    from .assembly_assets import glb
    from .step_instances import write_instances

    h, d = [
        align(next(r for r in study.robots if r.id == selection[key])) for key in ("host", "donor")
    ]
    rows, defs, groups = composed(h, d, selection["shift_mm"], selection["lift_mm"])
    libraries, shapes, shape = shape_library(defs)
    label = selection["id"]
    summary = {
        "candidate": label,
        "receiver_count": len(h["host"]),
        "transfer_count": len(d["donor"]),
        "failures": selection["failures"],
        "proposed_rails_installed": False,
        "unmeshed": sum(not defs[p["ref"]]["triangles"] for p in rows),
        "invalid_input_occurrences": sum(not defs[p["ref"]]["valid"] for p in rows),
        "geometry": "Two rigid groups, normalized to +X forward, +Z up. Host in slate, donor in teal. Mounts and handoff unresolved.",
    }
    save(root, "placements.json", {"definitions": defs, "groups": groups, "instances": rows})
    if fmt in ("glb", "both"):
        glb(
            None,
            {"definitions": defs, "instances": rows},
            root / "assembly.glb",
            libraries=libraries,
        )
    if fmt in ("step", "both"):
        path = root / "assembly.step"
        for ref in defs:
            shape(ref)
        write_instances(path, rows, defs, shapes, groups, profile="ap242")
        summary.update(step_sha256=sha(path), **verify_positions(path, rows))
    save(root, "export.json", summary)
    save(
        root,
        "provenance.json",
        {
            "title": f"{selection['host'].title()} + {selection['donor'].title()} intake · {label} · Concept"
        },
    )
    checks = []

    def check(code, passed, detail):
        checks.append({"code": code, "passed": passed, "detail": detail, "targets": []})

    check(
        "separation",
        not selection["box_pairs"],
        f"{selection['box_pairs']} unresolved box pairs after a {selection['shift_mm']:g} mm shift and {selection['lift_mm']:g} mm lift.",
    )
    check(
        "source",
        not summary["invalid_input_occurrences"],
        f"{summary['invalid_input_occurrences']} inherited invalid occurrences. {summary['unmeshed']} without display triangles.",
    )
    check(
        "screen",
        not selection["failures"],
        "Screening failures · " + ", ".join(selection["failures"])
        if selection["failures"]
        else "Selected layout passed the initial screening tests.",
    )
    if "field" in selection:
        field = selection["field"]
        check(
            "field",
            field["state"] == "complete",
            f"Simulated route · {field['scored']} L1 drops in {field['time_s']:.2f} s with ideal handoff.",
        )
    check(
        "interface",
        False,
        "Unconnected concept. Design and verify mounting, fasteners and transfer path before fabrication.",
    )
    save(root, "design-checks.json", {"checks": checks})


def witness(h, d, x, z):
    """Find one actual positive-volume conflict, never infer collision from a box."""
    from .exchange import placement
    from .robot_fleet import conflict_intervals

    a = np.array([r["bounds"] for r in h["host"]])
    b = np.array([r["bounds"] for r in d["donor"]])
    left, right, hi, di = conflict_intervals(a, b, z, 0)
    hits = np.flatnonzero((left < x) & (right > x))
    offset = np.array([x, 0, z])
    b = b + np.tile(offset, 2)
    overlap = np.minimum(a[hi[hits], 3:], b[di[hits], 3:]) - np.maximum(
        a[hi[hits], :3], b[di[hits], :3]
    )
    _, _, get = shape_library(h["tree"]["definitions"] | d["tree"]["definitions"])
    checked = 0
    for idx in hits[np.argsort(-np.prod(overlap, axis=1))[:18]]:
        p = h["host"][hi[idx]]
        q = d["donor"][di[idx]]
        mp = h["tree"]["definitions"][p["ref"]]
        mq = d["tree"]["definitions"][q["ref"]]
        if not all(r["kind"] == "Solid" and r["valid"] for r in (mp, mq)):
            continue
        tr = np.array(q["matrix"])
        tr[:3, 3] += offset
        one = get(p["ref"]).moved(placement(p["matrix"]))
        two = get(q["ref"]).moved(placement(tr))
        try:
            intersection = one.intersect(two)
            checked += 1
            solids = intersection.Solids()
            volume = sum(abs(s.Volume()) for s in solids)
            if volume > 0.001 and intersection.isValid():
                return {
                    "status": "overlap",
                    "host": p["id"],
                    "donor": q["id"],
                    "host_name": p["names"][-1],
                    "donor_name": q["names"][-1],
                    "mm3": volume,
                    "checked": checked,
                }
        except (ValueError, RuntimeError):
            continue
    return {"status": "inconclusive" if len(hits) else "disjoint boxes", "checked": checked}


if __name__ == "__main__":
    root = Path(sys.argv[1])
    study = FleetStudy.model_validate_json((root / "inputs.json").read_bytes())
    if len(sys.argv) > 2:
        export(root, study, json.loads((root / "candidate.json").read_bytes()), sys.argv[2])
    else:
        run(study, root)
