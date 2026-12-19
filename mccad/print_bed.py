"""Slice verified CAD parts locally on a shared bed. No printer or network commands."""

import hashlib
import json
import math
import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Annotated

from pydantic import Field

from .delivery import BundleRef, signed_bytes
from .packages import verified_manifest
from .production import SHOP_RATE
from .project_parts import Token, result_parts, stored_result
from .validation import Strict

APP = Path("/Applications/BambuStudio.app/Contents")
CONFIG = Path.home() / "Library/Application Support/BambuStudio/BambuStudio.conf"
PROFILES = APP / "Resources/profiles/BBL"
Names = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=150)]], Field(min_length=1, max_length=32)
]


class BedOptions(Strict):
    occurrences: Names
    filament_per_kg_minor: int | None = Field(default=None, ge=0, le=1000000)
    setup_minor: int = Field(default=800, ge=0, le=1000000)
    operator_minutes: int = Field(default=9, ge=0, le=1440)
    operator_hourly_minor: int = Field(default=SHOP_RATE * 100, ge=0, le=1000000)
    machine_hourly_minor: int = Field(default=0, ge=0, le=1000000)


class PrintBedRequest(BundleRef, BedOptions):
    pass


class LocalPrintBed(BedOptions):
    run: Token


def vendor_profile(kind, name):
    """Resolve only built-in presets. No paths, scripts or custom settings from a request."""
    directory = PROFILES / kind
    profile = {}
    seen = set()
    while name:
        if not isinstance(name, str) or Path(name).name != name or name in seen or len(seen) > 12:
            raise ValueError("Invalid or cyclic Bambu preset")
        file = directory / (name + ".json")
        if not file.is_file() or not file.resolve().is_relative_to(directory.resolve()):
            raise ValueError(
                "Choose a stock Bambu printer, filament and process in Bambu Studio and save those defaults."
            )
        data = json.loads(file.read_bytes())
        profile = data | profile
        seen.add(name)
        name = data.get("inherits")
    profile.pop("inherits", None)
    return profile


def settings():
    if not (APP / "MacOS/BambuStudio").is_file() or not CONFIG.is_file():
        raise ValueError(
            "Install Bambu Studio in Applications and select stock printer and filament profiles."
        )
    saved = json.loads(CONFIG.read_bytes())
    config = saved.get("presets", {})
    if not config.get("machine") or not config.get("process") or not config.get("filaments"):
        raise ValueError("Choose printer, process and filament defaults in Bambu Studio first.")
    profiles = {
        kind: vendor_profile(kind, name)
        for kind, name in (
            ("machine", config["machine"]),
            ("process", config["process"]),
            ("filament", config["filaments"][0]),
        )
    }
    for kind in ("process", "filament"):
        compatible = profiles[kind].get("compatible_printers")
        if compatible and config["machine"] not in compatible:
            raise ValueError("Choose matching stock presets in Bambu Studio.")
    # Bambu Studio stores BedType as a numeric preference, separately from process presets.
    # The CLI otherwise silently slices for a Cool Plate, even on a textured bed.
    bed = {
        "1": "Cool Plate",
        "2": "Engineering Plate",
        "3": "High Temp Plate",
        "4": "Textured PEI Plate",
    }
    surface = bed.get(str(saved.get("app", {}).get("curr_bed_type")))
    if not surface:
        raise ValueError("Select a supported build plate in Bambu Studio and save the settings.")
    profiles["process"]["curr_bed_type"] = surface
    return profiles


def saved_profile(presets=None):
    """Describe the same locally selected Bambu presets used by slice_bed. No paths or G-code."""
    try:
        if presets is None:
            presets = settings()
        machine, process, filament = (presets[k] for k in ("machine", "process", "filament"))
        nozzle = float(machine["nozzle_diameter"][0])
        layer = float(process["layer_height"])
        walls = int(process["wall_loops"])
        density = process["sparse_infill_density"]
        if not (
            0 < layer <= nozzle < 10
            and 0 < walls <= 100
            and re.fullmatch(r"\d+(?:\.\d+)?%", density)
        ):
            return None
        return {
            "printer": machine["name"],
            "process": process["name"],
            "filament": filament["name"],
            "nozzle_mm": nozzle,
            "layer_mm": layer,
            "walls": walls,
            "infill": density,
            "supports": str(process["enable_support"]).lower() in {"1", "true"},
        }
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        return None


def inputs(root, manifest, occurrences):
    if len(set(occurrences)) != len(occurrences):
        raise ValueError("Select each occurrence only once.")
    mapping = {
        occ: row["id"][5:]
        for row in result_parts(root, manifest, False)["items"]
        if row["id"].startswith("part:")
        for occ in row["occurrences"]
    }
    files = {}
    for occurrence in sorted(occurrences):
        name = mapping.get(occurrence)
        if not name or not re.fullmatch(r"[a-zA-Z0-9_.-]+", name):
            raise ValueError("Select occurrences in this CAD result.")
        files[occurrence] = signed_bytes(root, manifest, "part-" + name + ".stl")
    if sum(map(len, files.values())) > 250_000_000:
        raise ValueError("Select a smaller plate of parts.")
    return files


def run_cli(folder, profiles, objects, *, filenames=None, auto_orient=True, transforms=None):
    for kind, data in profiles.items():
        (folder / (kind + ".json")).write_text(json.dumps(data))
    names = []
    for i, data in enumerate(objects.values()):
        name = filenames[i] if filenames else f"item_{i + 1:02d}.stl"
        (folder / name).write_bytes(data)
        names.append(name)
    args = [
        str(APP / "MacOS/BambuStudio"),
        "--debug",
        "2",
        "--orient",
        "1" if auto_orient else "0",
        "--arrange",
        "0" if transforms else "1",
        "--load-settings",
        "machine.json;process.json",
        "--load-filaments",
        "filament.json",
        "--slice",
        "0",
        "--export-3mf",
        "plate.3mf",
        "--outputdir",
        str(folder),
        *names,
    ]
    t = time.monotonic()
    if transforms:
        from .workshop import place_native

        # Let Studio assign unique per-copy object IDs. Reposition only its
        # unsliced project, then run a fresh slice without auto-arranging it.
        template = args[: args.index("--slice")] + [
            "--export-3mf",
            "blank.3mf",
            "--outputdir",
            str(folder),
            *names,
        ]
        template[template.index("--arrange") + 1] = "1"
        build = subprocess.run(template, cwd=folder, check=False, capture_output=True, timeout=90)
        if build.returncode or not (folder / "blank.3mf").exists():
            raise ValueError("Studio could not create a plate for these pieces.")
        place_native(folder, dict(zip(names, [transforms[k] for k in objects], strict=True)))
        args = args[: -len(names)] + ["layout.3mf"]
    result = subprocess.run(args, cwd=folder, check=False, capture_output=True, timeout=240)

    if result.returncode or not (folder / "plate.3mf").exists():
        raise ValueError(
            f"Bambu Studio could not slice this plate (status {result.returncode}). Check bed size and stock printer profiles."
        )
    return round(time.monotonic() - t, 2)


def cents(value):
    return int(Decimal(str(value)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def costs(options, weight, rate, duration):
    per_kg = (
        options.filament_per_kg_minor
        if options.filament_per_kg_minor is not None
        else cents(Decimal(str(rate)) * 100)
    )
    if not 0 <= per_kg <= 1000000:
        raise ValueError("Check the filament price in the printer profile.")
    material = cents(Decimal(str(weight)) * per_kg / 1000)
    labor = cents(Decimal(options.operator_minutes) * options.operator_hourly_minor / 60)
    machine = cents(Decimal(duration) * options.machine_hourly_minor / 3600)
    return {
        "currency": "USD",
        "filament_per_kg_minor": per_kg,
        "material_minor": material,
        "setup_minor": options.setup_minor,
        "labor_minor": labor,
        "operator_minutes": options.operator_minutes,
        "operator_hourly_minor": options.operator_hourly_minor,
        "machine_minor": machine,
        "machine_hourly_minor": options.machine_hourly_minor,
        "home_minor": material,
        "commercial_minor": material + options.setup_minor + labor + machine,
        "scope": "One plate. Home counts filament only. Commercial adds one setup, one handling allowance and optional printer hours. No power, failures, tax, post-processing or shipping. No vendor quote or physical print.",
    }


def first_layer(gcode, labels):
    """First-layer outer walls only. Approximate G2/G3 curves for the screen."""
    paths = {name: [] for name in labels.values()}
    head = gcode.split("; CHANGE_LAYER", 2)
    if len(head) < 2:
        return paths
    current = None
    trace = None
    point = None
    wall = False
    for line in head[1].splitlines():
        if line.startswith("; start printing object, unique label id:"):
            current = labels.get(line.split(":")[-1].strip())
            trace = point = None
            wall = False
        elif line.startswith("; stop printing object"):
            current = None
        elif line.startswith("; FEATURE:"):
            wall = line.strip() == "; FEATURE: Outer wall"
            trace = None
        elif current and line.startswith(("G0 ", "G1 ", "G2 ", "G3 ")):
            cmd = line.split()[0]
            values = {
                k: float(v)
                for k, v in re.findall(r"([XYEIJ])(-?(?:\d+\.?\d*|\.\d+))", line.partition(";")[0])
            }
            if not ({"X", "Y"} & values.keys()):
                continue
            old = point
            point = [values.get("X", (old or [0, 0])[0]), values.get("Y", (old or [0, 0])[1])]
            if not wall or not old or values.get("E", 0) <= 0:
                trace = None
                continue
            if trace is None:
                trace = [old]
                paths[current].append(trace)
            if cmd in ("G2", "G3") and ("I" in values or "J" in values):
                x = old[0] + values.get("I", 0)
                y = old[1] + values.get("J", 0)
                start = math.atan2(old[1] - y, old[0] - x)
                end = math.atan2(point[1] - y, point[0] - x)
                sweep = (end - start) % (math.tau if cmd == "G3" else -math.tau)
                radius = math.hypot(old[0] - x, old[1] - y)
                steps = max(2, math.ceil(abs(sweep) * 10))
                for i in range(1, steps):
                    angle = start + sweep * i / steps
                    trace.append(
                        [
                            round(x + radius * math.cos(angle), 3),
                            round(y + radius * math.sin(angle), 3),
                        ]
                    )
            trace.append(point)
    return paths


def report(archive, objects, options, *, filenames=None):
    plates = ET.fromstring(archive.read("Metadata/slice_info.config"))
    if len(plates.findall("plate")) != 1:
        raise ValueError("These parts need multiple plates. Select fewer parts and slice again.")
    plate = plates.find("plate")
    metadata = {row.get("key"): row.get("value") for row in plate.findall("metadata")}
    if metadata.get("outside") != "false" or metadata.get("index") != "1":
        raise ValueError("Parts extend beyond the print bed.")
    names = {
        (filenames[i] if filenames else f"item_{i + 1:02d}.stl"): name
        for i, name in enumerate(objects)
    }
    printed = plate.findall("object")
    labels = {
        o.get("identify_id"): names.get(o.get("name"))
        for o in printed
        if o.get("skipped") == "false"
    }
    if len(printed) != len(names) or set(labels.values()) != set(objects):
        raise ValueError("The slicer omitted one or more selected parts.")
    if len(plate.findall("filament")) != 1:
        raise ValueError("Select one filament for the shared plate.")
    settings = json.loads(archive.read("Metadata/project_settings.config"))
    if archive.getinfo("Metadata/plate_1.gcode").file_size > 350_000_000:
        raise ValueError("The preview is too large. Select fewer parts.")
    raw = archive.read("Metadata/plate_1.gcode")
    code = raw[:8_000_000].decode("utf-8", "replace")
    header = code.split("; HEADER_BLOCK_END")[0]
    if not header.startswith("; HEADER_BLOCK_START") or len(header) > 6000:
        raise ValueError("Bambu did not produce a recognized toolpath header.")
    time_match = re.search(
        r"model printing time:\s*([^;]+); total estimated time:\s*([^\r\n]+)", header
    )
    layers = re.search(r"total layer number:\s*(\d+)", header)
    if not time_match or not layers:
        raise ValueError("Slicer did not report machine time and layers.")
    seconds = int(metadata["prediction"])
    weight = float(metadata["weight"])
    filament = plate.find("filament")
    if not math.isfinite(weight) or weight <= 0 or seconds <= 0:
        raise ValueError("Slicer did not report a valid weight or time.")
    version = next(
        (
            h.get("value")
            for h in plates.findall("header/header_item")
            if h.get("key") == "X-BBL-Client-Version"
        ),
        "",
    )
    paths = first_layer(code, labels)
    # Display nozzle positions on the physical bed. Bambu's motion commands
    # subtract the selected extruder offset. Never change the toolpath.
    offsets = settings.get("extruder_offset")
    if offsets and len(offsets) == 1:
        dx, dy = map(float, offsets[0].split("x"))
        if not math.isfinite(dx) or not math.isfinite(dy):
            raise ValueError("Invalid nozzle offset.")
        for lines in paths.values():
            for line in lines:
                line[:] = [[x + dx, y + dy] for x, y in line]
    if sum(len(line) for lines in paths.values() for line in lines) > 20000:
        paths = {}
    return {
        "slicer": "Bambu Studio",
        "version": version,
        "printer": settings["printer_settings_id"],
        "process": settings["print_settings_id"],
        "filament": settings["filament_settings_id"][0],
        "bed": settings["curr_bed_type"],
        "layer_mm": float(settings["layer_height"]),
        "infill": settings["sparse_infill_density"],
        "walls": int(settings["wall_loops"]),
        "support": metadata.get("support_used") == "true",
        "layers": int(layers[1]),
        "print_time": time_match[1].strip(),
        "total_time": time_match[2].strip(),
        "seconds": seconds,
        "grams": weight,
        "metres": float(filament.get("used_m")),
        "parts": list(objects),
        "plates": 1,
        "paths": paths,
        "slicer_header": header.strip(),
        "gcode_sha256": hashlib.sha256(raw).hexdigest(),
        "mesh_sha256": {k: hashlib.sha256(v).hexdigest() for k, v in objects.items()},
        "cost": costs(options, weight, settings["filament_cost"][0], seconds),
    }


def slice_bed(root, manifest, options):
    objects = inputs(root, manifest, options.occurrences)
    profiles = settings()
    try:
        with tempfile.TemporaryDirectory(prefix="outpace-bed-") as temp:
            folder = Path(temp)
            elapsed = run_cli(folder, profiles, objects)
            with zipfile.ZipFile(folder / "plate.3mf") as archive:
                result = report(archive, objects, options)
            if result["bed"] != profiles["process"]["curr_bed_type"]:
                raise ValueError("The sliced plate does not match the saved build surface.")
            if profiles["machine"].get("printable_area"):
                from .workshop import bed_area

                result["area"] = bed_area(profiles["machine"])
            return result | {"run": manifest["run"], "slicing_seconds": elapsed}
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Bambu Studio timed out. Try fewer parts.") from exc
    except (zipfile.BadZipFile, KeyError, IndexError, ET.ParseError) as exc:
        raise ValueError("Incomplete slicer output. Check your Bambu Studio profile.") from exc


def project_print_bed(request):
    root, manifest, _, _ = verified_manifest(request.handle)
    return slice_bed(root, manifest, request)


def desktop_print_bed(request):
    root, manifest = stored_result(request.run)
    return slice_bed(root, manifest, request)
