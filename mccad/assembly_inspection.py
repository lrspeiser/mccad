"""Reopen the exact published STEP in an isolated worker. No reference assembly needed."""

import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .api import worker
from .assembly_edit import Handle
from .delivery import signed_bytes
from .packages import verified_manifest
from .validation import Strict


class InspectAssembly(Strict):
    handle: Handle


def _occurrences(solids, properties):
    """Match only unambiguous native centers. Keep anonymous STEP indices otherwise."""
    entries = properties.get("occurrences", {})
    if entries and len(entries) == len(solids):
        remaining = dict(entries)
        result = {}
        for solid in solids:
            import math

            point = solid.Center().toTuple()
            names = [
                name
                for name, row in remaining.items()
                if len(row.get("center_mm", [])) == 3 and math.dist(row["center_mm"], point) < 1e-5
            ]
            if len(names) != 1:
                break
            name = names[0]
            del remaining[name]
            result[name] = solid
        if not remaining:
            return result, "occurrence"
    return {f"solid_{n}": solid for n, solid in enumerate(solids, 1)}, "STEP solid"


def headline(summary):
    if summary["invalid"]:
        return "Invalid solids · " + ", ".join(summary["invalid"][:3])
    if summary["status"] == "incomplete":
        return "Incomplete check · " + (
            "inspect " + ", ".join(summary["unresolved"][0][:-1])
            if summary["unresolved"]
            else "select a smaller assembly"
        )
    if summary["positive_volume_pairs"]:
        a, b, _ = summary["largest_mm3"][0]
        return f"Check overlap · {a} and {b}"
    if offsets := summary["possible_axis_offsets_move_first_xyz_mm_and_axis_count"]:
        a, b, _, _ = offsets[0]
        return f"Check alignment · {a} and {b}"
    if summary["contact_groups"] > 1:
        return f"{summary['contact_groups']} separate groups · check mounting or intended clearance"
    if alternatives := summary["other_concentric_seats_part_trial_shift_xyz_mm_neighbors"]:
        return f"Confirm mounting position · {alternatives[0][0]}"
    if polar := summary["direction_sensitive_check_ends_against_drawing"]:
        return "Check which end faces outward · " + polar[0]["part"]
    if phase := summary["check_side_or_phase_not_resolved_by_concentric_fit"]:
        return "Check the seated side and orientation · " + phase[0]
    return "No issues flagged in the static fit screen"


def inspect_solids(solids, properties):
    from .assembly_verifier import verify

    if not solids:
        raise ValueError("No solids in this STEP")
    if len(solids) > 96:
        raise ValueError("Select a smaller assembly of up to 96 solids")
    bodies, labels = _occurrences(solids, properties)
    report = verify(bodies)
    report["summary"].update(
        headline=headline(report["summary"]), labels=labels, solids=len(solids)
    )
    return report


def measure(root):
    import cadquery as cq

    from .packages import save

    step = root / "assembly.step"
    source = root / "properties.json"
    props = json.loads(source.read_bytes()) if source.exists() else {}
    report = inspect_solids(cq.importers.importStep(str(step)).solids().vals(), props)
    report["summary"]["step_sha256"] = hashlib.sha256(step.read_bytes()).hexdigest()
    save(root, "assembly-verification.json", report)


def inspect_folder(root):
    worker("assembly_inspection", root, timeout_s=90)
    return json.loads((root / "assembly-verification.json").read_bytes())["summary"]


def inspect_bundle(request: InspectAssembly):
    root, manifest, _, _ = verified_manifest(request.handle)
    with TemporaryDirectory() as stage:
        folder = Path(stage)
        for key in ("assembly.step", "properties.json"):
            if key == "assembly.step" or key in manifest["sha256"]:
                (folder / key).write_bytes(signed_bytes(root, manifest, key))
        summary = inspect_folder(folder)
        return {"run": request.handle.split(".")[0], "assembly_check": summary}


if __name__ == "__main__":
    measure(Path(sys.argv[1]))
