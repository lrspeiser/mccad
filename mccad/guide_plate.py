"""Prepare a local Bambu Studio plate for selected parts or a saved Make step. No printer connection."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4
from xml.dom import minidom
from xml.etree import ElementTree as ET

from pydantic import Field

from . import print_bed
from .api import outputs
from .make_guide import GuideTarget, snapshot
from .packages import sha
from .project_parts import stored_result


class PrintStep(GuideTarget):
    step: int = Field(ge=1, le=100)
    guide_id: str = Field(pattern=r"^[0-9a-f]{64}$")


def selection(request, data):
    guide = data["guide"]
    if not guide or request.guide_id != data.get("guide_id"):
        raise ValueError(data.get("stale_reason") or "The build guide changed. Reopen Make.")
    if not data.get("printer_profile"):
        raise ValueError("Save compatible stock presets in Bambu Studio and refresh Make.")
    if request.step > len(guide["steps"]):
        raise ValueError("Choose a print step in this guide.")
    row = guide["steps"][request.step - 1]
    if not row.get("print_step"):
        raise ValueError("Choose a print step in this guide.")
    make = {k for i in guide["instructions"] if i["route"] == "make" for k in i["items"]}
    groups = {r["id"]: r["occurrences"] for r in data["items"] if r["id"] in row["items"]}
    allowed = {v for group in groups.values() for v in group}
    chosen = row.get("occurrences")
    if chosen is None:
        if any(len(group) > 1 for group in groups.values()):
            raise ValueError("Refresh Make to select exact copies of repeated parts.")
        chosen = sorted(allowed)
    if len(chosen) != len(set(chosen)) or set(chosen) - allowed:
        raise ValueError("The step contains unrelated or duplicate parts. Refresh Make.")
    printable = {
        v for k, group in groups.items() if k in make and k.startswith("part:") for v in group
    }
    parts = [key for key in chosen if key in printable]
    if not parts:
        raise ValueError("No modeled parts to make in this print step.")
    return print_bed.BedOptions(occurrences=parts)


def orient(raw):
    """Put the most extensive planar exterior on the bed with a proper rotation, at 1:1."""
    import numpy as np

    if len(raw) < 134 or len(raw) != 84 + 50 * int.from_bytes(raw[80:84], "little"):
        raise ValueError("This plate needs a binary STL exported from the model.")
    dtype = [("normal", "<f4", 3), ("points", "<f4", (3, 3)), ("attr", "<u2")]
    mesh = np.frombuffer(raw, dtype=dtype, offset=84).copy()
    v = mesh["points"]
    if not np.isfinite(v).all():
        raise ValueError("Invalid coordinates in print mesh.")
    lo, hi = v.min(axis=(0, 1)), v.max(axis=(0, 1))
    if np.any(hi - lo < 0.001) or np.any(hi - lo > 10000):
        raise ValueError("Check part dimensions before printing.")
    areas = np.linalg.norm(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), axis=1) / 2
    contacts = []
    for k in (2, 1, 0):
        for sign, edge in [(-1, lo[k]), (1, hi[k])]:
            mask = (np.abs(v[:, :, k] - edge) < 1e-4).all(axis=1)
            contacts.append((float(areas[mask].sum()), k, sign))
    area, axis, sign = max(contacts, key=lambda t: t[0])
    if area < 0.01:
        raise ValueError("No flat bed face found. Orient the part manually in Bambu Studio.")
    # Cyclic permutations preserve handedness. Flip two axes together for a positive bed face.
    axes = [(axis + 1) % 3, (axis + 2) % 3, axis]
    for array in (v, mesh["normal"]):
        array[...] = array[..., axes] * [1, -sign, -sign]
    v -= v.min(axis=(0, 1))
    return raw[:84] + mesh.tobytes(), {
        "bed_face": ("+" if sign > 0 else "-") + "XYZ"[axis],
        "contact_mm2": round(area, 3),
        "size_mm": [round(float(x), 4) for x in v.max(axis=(0, 1))],
    }


def preview_file(archive, output, info, machine):
    """Match Bambu's SkipModel export. Editable 3MF imports invalidate the saved slice."""
    model = "3D/3dmodel.model"
    settings = "Metadata/model_settings.config"
    slices = "Metadata/slice_info.config"
    # Keep Bambu's original namespace prefixes in the core model.
    with minidom.parseString(archive.read(model)) as doc:
        for tag in ("resources", "build"):
            (node,) = doc.getElementsByTagName(tag)
            for child in list(node.childNodes):
                node.removeChild(child)
        core = doc.toxml(encoding="UTF-8")
    config = ET.fromstring(archive.read(settings))
    for tag in ("object", "assemble"):
        for node in config.findall(tag):
            config.remove(node)
    plate = config.find("plate")
    if plate is None or plate.find("metadata[@key='gcode_file']") is None:
        raise ValueError("Missing Bambu plate toolpath reference.")
    for node in plate.findall("model_instance"):
        plate.remove(node)
    slice_info = ET.fromstring(archive.read(slices))
    printer = slice_info.find("plate/metadata[@key='printer_model_id']")
    if printer is not None and not printer.get("value"):
        printer.set(
            "value", print_bed.vendor_profile("machine", machine["printer_model"])["model_id"]
        )
    changes = {
        model: core,
        settings: ET.tostring(config, encoding="utf-8", xml_declaration=True),
        slices: ET.tostring(slice_info, encoding="utf-8", xml_declaration=True),
    }
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as preview:
        for path in archive.namelist():
            if path.startswith("3D/") and path != model or path == "Metadata/cut_information.xml":
                continue
            preview.writestr(path, changes[path] if path in changes else archive.read(path))
    with zipfile.ZipFile(output) as check:
        if hashlib.sha256(check.read("Metadata/plate_1.gcode")).hexdigest() != info["gcode_sha256"]:
            raise ValueError("The saved toolpath changed. Prepare this step again.")
    return [w.get("msg", "Slicer warning") for w in slice_info.findall("plate/warning")]


class MakePlate(GuideTarget):
    revision: str
    occurrences: print_bed.Names
    profile: dict[str, str | float | bool | int]


def plate_selection(request, data):
    if isinstance(request, PrintStep):
        return selection(request, data)
    if data["revision"] != request.revision:
        raise ValueError("The CAD changed. Reopen Make.")
    if not data["printer_profile"] or data["printer_profile"] != request.profile:
        raise ValueError("Printer presets changed. Refresh Make before slicing.")
    allowed = {
        key for row in data["items"] if row["id"].startswith("part:") for key in row["occurrences"]
    }
    chosen = request.occurrences
    if not set(chosen) <= allowed or len(set(chosen)) != len(chosen):
        raise ValueError("Select distinct modeled copies in this CAD version.")
    return print_bed.BedOptions(occurrences=chosen)


def make_receipt(folder, plate, info, request, warnings, orientation):
    # Publish only the editable, arranged project. Keep machine code out of standalone files.
    files = folder / "files"
    files.mkdir()
    token = uuid4().hex
    path = files / ("Outpace-plate-" + token[:10] + ".3mf")
    plate.rename(path)
    descriptions = {
        "bed_temperature_too_high_than_filament": "Bambu flagged a high bed temperature for this filament. Check the bed and material presets.",
    }
    receipt = {
        "run": request.run,
        "revision": request.revision,
        "folder": token,
        "process": "print",
        "label": f"Bambu plate · {len(info['parts'])} pieces · {info['total_time']} · {info['grams']:g} g",
        "warning": " ".join(
            [descriptions.get(w, "Bambu warning · " + w.replace("_", " ")) for w in warnings]
            + ["Review orientation, supports and clearances in Bambu Studio before printing."]
        ),
        "files": [{"filename": path.name, "sha256": sha(path), "bytes": path.stat().st_size}],
        "plate": {
            k: info[k]
            for k in ("printer", "parts", "total_time", "grams", "bed", "filament", "gcode_sha256")
        },
        "paths": info["paths"],
        "orientation": orientation,
    }
    os.rename(files, folder.parent / token)
    return receipt


def prepare_make_plate(request: MakePlate) -> dict[str, object]:
    """Prepare a single editable local Bambu Studio 3MF with each selected CAD occurrence once. Pass revision and exact saved printer_profile from make_guide_read as profile. No printing, upload or app launch."""
    return _prepare(request)


def prepare_print_step(request: PrintStep) -> dict[str, object]:
    """Slice the current Make print step locally, returning its Bambu 3MF filename and settings. Use the 1-based step and guide_id from make_guide_read. Never sends jobs or opens an app."""
    return _prepare(request)


def _prepare(request):
    data = snapshot(request)
    options = plate_selection(request, data)
    root, manifest = stored_result(request.run)
    profiles = print_bed.settings()
    profile = data["printer_profile"]
    if print_bed.saved_profile(profiles) != profile:
        raise ValueError("The selected printer settings changed. Reopen Make.")
    objects = {}
    orientation = {}
    for key, raw in print_bed.inputs(root, manifest, options.occurrences).items():
        objects[key], orientation[key] = orient(raw)
    label = (
        re.sub(r"[^a-zA-Z0-9_.-]+", "-", next(iter(objects)))[:50]
        if len(objects) == 1
        else f"{len(objects)}-parts"
    )
    destination = "manufacturing" if isinstance(request, MakePlate) else "print-plates"
    base = outputs() / "desktop" / destination
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    if base.resolve() != outputs().resolve() / "desktop" / destination:
        raise ValueError("Use a local print folder in this workspace.")
    try:
        with tempfile.TemporaryDirectory(dir=base) as temp:
            folder = Path(temp)
            names = [
                f"{i + 1:02d}-{re.sub('[^a-zA-Z0-9_.-]+', '-', k)[:60]}.stl"
                for i, k in enumerate(objects)
            ]
            extra = {}
            if isinstance(request, MakePlate) and profiles["machine"].get("printable_area"):
                from .workshop import bed_area, positioned

                _, extra["transforms"] = positioned(
                    objects,
                    {k: row["size_mm"] for k, row in orientation.items()},
                    bed_area(profiles["machine"]),
                )
            print_bed.run_cli(
                folder, profiles, objects, filenames=names, auto_orient=False, **extra
            )
            plate = folder / "plate.3mf"
            with zipfile.ZipFile(plate) as archive:
                info = print_bed.report(archive, objects, options, filenames=names)
                config = json.loads(archive.read("Metadata/project_settings.config"))
                if (
                    any(
                        info[k] != profile[k]
                        for k in ("printer", "process", "filament", "walls", "layer_mm", "infill")
                    )
                    or info["bed"] != profiles["process"]["curr_bed_type"]
                    or float(config["nozzle_diameter"][0]) != profile["nozzle_mm"]
                    or (str(config["enable_support"]).lower() in {"1", "true"})
                    != profile["supports"]
                ):
                    raise ValueError(
                        "Slicer settings differ from your saved printer profile. Refresh Make."
                    )
                preview = folder / "plate.gcode.3mf"
                warnings = preview_file(archive, preview, info, profiles["machine"])
            if (
                plate_selection(request, snapshot(request)) != options
                or print_bed.settings() != profiles
            ):
                raise ValueError("Parts or printer settings changed. Reopen Make.")
            if isinstance(request, MakePlate):
                return make_receipt(folder, plate, info, request, warnings, orientation)
            digest = sha(preview)
            stem = f"Outpace-Step-{request.step}-{label}-{digest[:12]}"
            name = stem + ".gcode.3mf"
            project = stem + ".3mf"
            os.replace(plate, base / project)
            os.replace(preview, base / name)
            return {
                "run": request.run,
                "guide_id": request.guide_id,
                "step": request.step,
                "filename": name,
                "editable_filename": project,
                "warnings": warnings,
                "sha256": digest,
                "orientation": orientation,
                "printer_profile": profile,
                **{
                    k: info[k]
                    for k in (
                        "parts",
                        "bed",
                        "grams",
                        "layers",
                        "total_time",
                        "seconds",
                        "gcode_sha256",
                    )
                },
            }
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Bambu Studio timed out preparing the plate.") from exc
    except (KeyError, IndexError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise ValueError(
            "Bambu Studio returned an incomplete project. Check the selected presets."
        ) from exc
