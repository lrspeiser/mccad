"""Carry the actual bounded tool-removal solids across orthogonal workholding changes."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cadquery as cq

from .cam_geometry import VOL_EPS, box, checked_part, simulate
from .cam_sequence import CamSequence
from .packages import save, sha
from .solids import extents
from .travel_check import volume


def pose(setup):
    axis, angle = {
        "top": ((1, 0, 0), 0),
        "bottom": ((1, 0, 0), 180),
        "front": ((1, 0, 0), -90),
        "back": ((1, 0, 0), 90),
        "left": ((0, 1, 0), 90),
        "right": ((0, 1, 0), -90),
    }[setup.orientation]
    return cq.Location(tuple(setup.part_offset_mm)) * cq.Location((0, 0, 0), axis, angle)


def checked_copy(shape, path):
    if len(shape.Solids()) != 1 or not shape.isValid():
        raise ValueError("Expected one connected remaining workpiece")
    cq.exporters.export(shape, str(path))
    loaded = checked_part(path)
    if abs(volume(loaded) - volume(shape)) > VOL_EPS or any(
        abs(a - b) > 1e-6 for a, b in zip(extents(shape), extents(loaded), strict=True)
    ):
        raise ValueError("Workpiece changed on STEP readback")
    return loaded


def sequence(root, pinned, request):
    first = request.setups[0]
    if first.source.kind == "native":
        part = checked_part(pinned / f"part-{first.part}.step")
    else:
        from .cad_reopen import reopen_exchange

        parts, _, _ = reopen_exchange(pinned)
        part = parts[first.part]
    master = box(first.stock).moved(pose(first).inverse)
    checked_copy(part, root / "target.step")
    checked_copy(master, root / "blank.step")
    results = []
    problems = []
    carried = None
    previous = None
    prev_output = None
    for i, setup in enumerate(request.setups, 1):
        frame = pose(setup)
        prefix = f"setup-{i}-"
        proposed = box(setup.stock)
        expected = master.moved(frame)
        if any(
            abs(x - y) > 1e-6 for x, y in zip(extents(proposed), extents(expected), strict=True)
        ):
            problems.append(
                {
                    "code": "STOCK_FRAME_MISMATCH",
                    "station": i,
                    "expected_mm": list(extents(expected)),
                    "given_mm": list(extents(proposed)),
                }
            )
            break
        target = part.moved(frame)
        initial = None
        if carried is not None:
            incoming = frame * previous.inverse
            # Reopen the last exported nominal and both tolerance extremes before indexing.
            initial = tuple(obj.moved(incoming) for obj in carried)
        begin = initial[0] if initial else proposed
        input_file = root / (prefix + "in.step")
        checked_copy(begin, input_file)
        with TemporaryDirectory(dir=root) as temp:
            stage = Path(temp)
            checked_copy(target, stage / "cam-target.step")
            stock = simulate(stage, setup, incoming=initial, final=i == len(request.setups))
            report = json.loads((stage / "cam-simulation.json").read_text())
            # An interrupted workholding sequence can never be released as a complete part.
            if any(len(obj.Solids()) != 1 or not obj.isValid() for obj in stock):
                report["issues"].append({"code": "DISCONNECTED_WORKPIECE"})
                report["status"] = "blocked"
            if initial:
                delta = abs(results[-1]["remaining_mm3"] - report["stock_volume_mm3"])
                if delta > VOL_EPS:
                    raise ValueError("Stock volume changed when indexing")
            if report["status"] == "passed":
                if all(obj is stock[0] for obj in stock):
                    carried = (checked_part(stage / "cam-remaining.step"),) * 3
                else:
                    carried = (
                        checked_part(stage / "cam-remaining.step"),
                        checked_copy(stock[1], stage / "minimum.step"),
                        checked_copy(stock[2], stage / "maximum.step"),
                    )
            for row in report["issues"]:
                problems.append({**row, "station": i})
            save(stage, "cam-simulation.json", report)
            details = setup.model_dump(mode="json", exclude={"source"})
            save(stage, "setup.json", details)
            for item in stage.iterdir():
                item.rename(root / (prefix + item.name))
            remaining = root / (prefix + "cam-remaining.step")
            results.append(
                {
                    "station": i,
                    "orientation": setup.orientation,
                    "machine": setup.machine.id,
                    "offset_mm": setup.part_offset_mm,
                    "input_sha256": sha(input_file),
                    "previous_output_sha256": prev_output,
                    "remaining_mm3": volume(stock[0]),
                    "output_sha256": sha(remaining) if remaining.exists() else None,
                    **report,
                }
            )
            prev_output = results[-1]["output_sha256"]
            if problems:
                break
            previous = frame
    if not problems:
        # Reconstruct in part-local coordinates and compare the actual nominal solid both ways.
        final = checked_copy(carried[0].moved(previous.inverse), root / "finished.step")
        residual = volume(final.cut(part))
        gouge = volume(part.cut(final))
        if (
            residual > request.setups[-1].max_residual_mm3 + VOL_EPS
            or gouge > request.setups[-1].max_gouge_mm3 + VOL_EPS
        ):
            (root / "finished.step").rename(root / "rejected-readback.step")
            problems.append(
                {
                    "station": len(results),
                    "code": "FINAL_READBACK_MISMATCH",
                    "uncut_mm3": residual,
                    "gouge_mm3": gouge,
                }
            )
    if results:
        (root / "assembly.glb").write_bytes(
            (root / f"setup-{len(results)}-assembly.glb").read_bytes()
        )
    save(
        root,
        "cam-sequence.json",
        {
            "version": "cam-sequence.v1",
            "part": first.part,
            "planned": len(request.setups),
            "status": "blocked" if problems else "passed",
            "stations": results,
            "issues": problems,
            "posted": False,
            "stock_dimensions_mm": [
                b - a for a, b in zip(extents(master)[:3], extents(master)[3:], strict=True)
            ],
            "stock_material": first.stock.material,
            "files": {
                p.name: sha(p)
                for p in root.iterdir()
                if p.is_file() and p.name != "sequence-input.json"
            },
            "scope": "Rigid indexed setups, rectangular raw stock and explicit removal paths. Repositioning, tool changes, holding forces and machine execution require separate review.",
        },
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    sequence(
        root,
        root / sys.argv[2],
        CamSequence.model_validate_json((root / "sequence-input.json").read_bytes()),
    )
