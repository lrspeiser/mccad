"""Machine-independent local manufacturing handoffs for the exact CAD version in chat."""

import csv
import json
import math
import os
import struct
import tempfile
import zipfile
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
from xml.sax.saxutils import escape

from pydantic import Field, StringConstraints

from .api import outputs, worker
from .delivery import signed_bytes
from .make_guide import GuideTarget, snapshot, target
from .packages import save, sha
from .project_parts import json_file, stored_result
from .validation import Strict

Process = Literal[
    "print", "router", "laser", "waterjet", "mill", "lathe", "sheet", "mold", "supplier", "bom"
]
Detail = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]+$"
    ),
]
CHECKS = {
    "print": "Check the bed face, minimum walls, supports and fit after cooling.",
    "router": "Review inside radii, cutter reach, hold-down tabs and stock thickness. Use STEP for pockets.",
    "laser": "Review kerf, minimum webs and stock thickness before cutting.",
    "waterjet": "Review kerf, pierce locations, taper and stock thickness.",
    "mill": "Check cutter reach, internal corner radii, datums and clamping. Review access from each side.",
    "lathe": "Check the rotation axis, chuck allowance, shoulders, grooves and any secondary operations.",
    "sheet": "Confirm thickness, inside radii, tooling, grain, bend allowance and sequence.",
    "mold": "Review draft, consistent walls, ribs, undercuts, gate and parting line with the toolmaker.",
    "supplier": "Confirm material, quantity, critical dimensions, finish and tolerances before ordering.",
    "bom": "One assembly. Check sourcing, stock thickness and quantities before ordering.",
}


class Choice(Strict):
    process: Process
    part: Annotated[str, Field(pattern=r"^part:[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$")] | None = None
    material: Detail | None = None
    tolerances: Detail | None = None
    finish: Detail | None = None


class Export(GuideTarget):
    choice: Choice


def indexed_mesh(raw):
    if (
        len(raw) < 134
        or len(raw) != 84 + 50 * int.from_bytes(raw[80:84], "little")
        or len(raw) > 100_000_000
    ):
        raise ValueError("Choose a smaller binary STL.")

    vertices = {}
    faces = []
    for rec in struct.iter_unpack("<12fH", memoryview(raw)[84:]):
        ids = []
        for j in (3, 6, 9):
            xyz = rec[j : j + 3]
            if not all(math.isfinite(v) for v in xyz):
                raise ValueError("Invalid mesh coordinates.")
            ids.append(vertices.setdefault(xyz, len(vertices)))
        if len(set(ids)) != 3:
            raise ValueError("Degenerate mesh. Check the part or use STEP.")
        faces.append(ids)
    return vertices, faces


def mesh_file(path, raw, title):
    plate_file(path, {title: raw}, {})


def plate_file(path, parts, transforms):
    """3MF core objects with distinct IDs and rigid build transforms, in millimetres."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>',
        )
        z.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        )
        with z.open("3D/3dmodel.model", "w") as model:
            model.write(
                b'<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'
            )
            for index, (key, raw) in enumerate(parts.items(), 1):
                name = escape(key, {'"': "&quot;"})
                vertices, faces = indexed_mesh(raw)
                model.write(
                    f'<object id="{index}" type="model" name="{name}"><mesh><vertices>'.encode()
                )
                for x, y, zcoord in vertices:
                    model.write(f'<vertex x="{x:.9g}" y="{y:.9g}" z="{zcoord:.9g}"/>'.encode())
                model.write(b"</vertices><triangles>")
                for a, b, c in faces:
                    model.write(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>'.encode())
                model.write(b"</triangles></mesh></object>")
            model.write(b"</resources><build>")
            for index, key in enumerate(parts, 1):
                attr = f' transform="{transforms[key]}"' if key in transforms else ""
                model.write(f'<item objectid="{index}"{attr}/>'.encode())
            model.write(b"</build></model>")


def bill(path, rows, choice, thickness):
    def cell(value):
        s = str(value or "")
        return "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s

    with path.open("w", newline="", encoding="utf-8") as stream:
        csvout = csv.writer(stream)
        # 971 Hub interprets the optional Thickness field as inches.
        csvout.writerow(
            [
                "Part Name",
                "Part Number",
                "Quantity",
                "Material",
                "Vendor",
                "Description",
                "Thickness",
                "Tolerances",
                "Finish",
            ]
        )
        for row in rows:
            csvout.writerow(
                list(
                    map(
                        cell,
                        [
                            row["item"],
                            row.get("sku") or row["id"].split(":", 1)[-1],
                            row["quantity"],
                            choice.material if choice.part else "",
                            row.get("vendor"),
                            choice.process if choice.part else row["method"],
                            f"{thickness / 25.4:.8f} in" if thickness else "",
                            choice.tolerances,
                            choice.finish,
                        ],
                    )
                )
            )


def part_job(folder, root, manifest, data, choice, row, *, review=False):
    key = row["id"][5:]
    mode = "review" if review else choice.process
    files = folder / "files"
    step = signed_bytes(root, manifest, f"part-{key}.step")
    if mode in {"mill", "lathe", "router", "print", "sheet", "mold", "supplier"}:
        (files / (key + ".step")).write_bytes(step)
    if mode == "print":
        from .guide_plate import orient

        raw = signed_bytes(root, manifest, f"part-{key}.stl")
        try:
            raw, pose = orient(raw)
        except ValueError:
            pose = {"bed_face": "Original CAD orientation. Check placement in your slicer."}
        mesh_file(files / (key + ".3mf"), raw, key)
        (files / (key + ".stl")).write_bytes(raw)
        return {"orientation": pose}
    flat = next(
        (
            f
            for f in json_file(root, manifest, "flat-patterns.json", {}).get("parts", [])
            if f["part"] == key
        ),
        None,
    )
    if flat:
        raw = signed_bytes(root, manifest, f"flat-{key}.dxf")
        (folder / "flat.dxf").write_bytes(raw)
        if mode in {"supplier", "sheet"}:
            (files / (key + "-bend-layout.dxf")).write_bytes(raw)
            for suffix in ("-bends.csv", ".step"):
                name = "flat-" + key + suffix
                if name in manifest["sha256"]:
                    (files / name).write_bytes(signed_bytes(root, manifest, name))
    notes = [
        f"Quantity per assembly - {row['quantity']}",
        f"Material - {choice.material or 'Unspecified'}",
        f"Tolerances - {choice.tolerances or 'Unspecified'}",
        f"Finish - {choice.finish or 'Unspecified'}",
        CHECKS[choice.process],
    ]
    (folder / "source.step").write_bytes(step)
    save(
        folder,
        "job.json",
        {
            "part": key,
            "process": mode,
            "project": data["project"],
            "revision": data["revision"],
            "label": row["item"],
            "notes": notes,
            "flat": flat,
        },
    )
    worker("manufacture_geometry", folder)
    result = json.loads((folder / "result.json").read_text())
    if result.get("error"):
        raise ValueError(result["error"])
    return result


def export_manufacturing_files(request: Export) -> dict[str, object]:
    """Create downloadable review files locally for one exact part ID from make_guide_read. Use process=bom without part for the assembly CSV. Never slices, uploads, orders or drives machinery."""
    data = snapshot(request, read_printer=False)
    choice = request.choice
    mode = choice.process
    rows = data["items"]
    if mode == "bom":
        if any((choice.part, choice.material, choice.tolerances, choice.finish)):
            raise ValueError("BOM covers the complete assembly. Omit part and process details.")
        label = "Assembly"
    else:
        rows = [r for r in rows if r["id"] == choice.part]
        if len(rows) != 1:
            raise ValueError("Pick one modeled part in this version.")
        label = rows[0]["item"]
    root, manifest = stored_result(request.run)
    if manifest["revision"] != data["revision"]:
        raise ValueError("Version changed. Refresh Make.")
    base = outputs() / "desktop" / "manufacturing"
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    if base.resolve() != outputs().resolve() / "desktop" / "manufacturing":
        raise ValueError("Use the local manufacturing folder.")
    with tempfile.TemporaryDirectory(dir=base) as temp:
        folder = Path(temp)
        files = folder / "files"
        files.mkdir()
        result = (
            {}
            if mode == "bom"
            else part_job(
                folder, root, manifest, data | {"project": request.project}, choice, rows[0]
            )
        )
        if mode in {"supplier", "bom"}:
            bill(files / "BOM.csv", rows, choice, result.get("thickness_mm"))
        warning = CHECKS[mode]
        if result.get("profile_issue"):
            warning = "No flat DXF. " + result["profile_issue"] + " " + warning
        if result.get("orientation"):
            warning = "Bed face · " + result["orientation"]["bed_face"] + ". " + warning
        if "thickness_mm" in result:
            warning = f"Blank · {result['thickness_mm']:g} mm. " + warning
        if data.get("overlaps"):
            warning += f" Review {data['overlaps']} CAD overlaps."
        key = choice.part[5:] if choice.part else "assembly"
        record = dict(
            run=request.run,
            revision=data["revision"],
            label=label,
            request_files=sorted(
                f.name
                for f in files.iterdir()
                if f.suffix
                in {
                    "print": {".stl", ".step"},
                    "router": {".step", ".dxf"},
                    "laser": {".svg", ".dxf"},
                    "mill": {".pdf"},
                    "lathe": {".pdf", ".step"},
                    "waterjet": {".dxf"},
                    "sheet": {".dxf", ".pdf", ".step"},
                    "mold": {".step", ".pdf"},
                    "supplier": {".step", ".pdf", ".csv"},
                    "bom": {".csv"},
                }[mode]
            ),
            process=mode,
            part=choice.part,
            warning=warning,
            **result,
        )
        if mode != "bom":
            receipt = dict(
                **record,
                quantity=rows[0]["quantity"],
                units="mm",
                request=choice.model_dump(),
                status="Review only. Confirm material, tolerances, stock and setup. No machine instructions.",
                sha256={p.name: sha(p) for p in files.iterdir()},
            )
            save(files, "review.json", receipt)
            package = folder / f"Outpace-{key}-{mode}.zip"
            with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as z:
                for p in sorted(files.iterdir()):
                    z.write(p, p.name)
            package.rename(files / package.name)
        entries = [
            {"filename": p.name, "sha256": sha(p), "bytes": p.stat().st_size}
            for p in sorted(files.iterdir())
            if p.suffix != ".json"
        ]
        if snapshot(request, read_printer=False)["revision"] != record["revision"]:
            raise ValueError("The CAD changed. Refresh Make.")

        token = uuid4().hex
        os.rename(files, base / token)
        return record | {"folder": token, "files": entries}


Rate = Annotated[float, Field(ge=0, le=1000000, allow_inf_nan=False)]


class CuttingRates(Strict):
    """USD assumptions supplied explicitly for this part and gauge."""

    process: Literal["laser", "waterjet"]
    setup_per_batch: Rate
    stock_per_square_metre: Rate
    cut_per_metre: Rate
    start_per_contour: Rate
    handling_per_piece: Rate


def cutting_scenario(measured, count, rates):
    if "cut_length_mm" not in measured:
        raise ValueError("No verified cut geometry to price. Review the part or use STEP.")
    costs = {
        "stock": measured["blank_area_mm2"] * rates.stock_per_square_metre / 1e6,
        "cut": measured["cut_length_mm"] * rates.cut_per_metre / 1000,
        "starts": measured["contours"] * rates.start_per_contour,
        "handling": rates.handling_per_piece,
    }
    from .production import LOTS

    lots = []
    for volume in LOTS:
        total = rates.setup_per_batch + volume * count * sum(costs.values())
        lots.append(
            {
                "assemblies": volume,
                "pieces": volume * count,
                "batch_usd": round(total, 2),
                "per_assembly_usd": round(total / volume, 4),
            }
        )
    return {
        "basis": "Scenario only. One setup per part type per batch, rectangular blank per piece. Excludes nesting, finishing, assembly, tax and freight.",
        "rates_usd": rates.model_dump(),
        "per_piece_usd": costs,
        "lots": lots,
    }


def register(server, context):
    from .material_review import register as register_materials

    request = target(context)
    register_materials(server, request)

    @server.tool()
    def manufacturing_parts() -> dict[str, object]:
        """List modeled part IDs, occurrences and routes on the currently visible version. Select by exact occurrence or name."""
        data = snapshot(request, read_printer=False)
        from .workshop import inventory

        return {
            k: data[k]
            for k in ("revision", "run", "items", "overlaps", "material_key", "materials")
        } | {
            "equipment": inventory().model_dump(),
            "instructions": (data["guide"] or {}).get("instructions", []),
        }

    @server.tool()
    def plan_manufacturing(process: Process, occurrences: list[str]) -> dict[str, object]:
        """Show one visual Make selection in chat. Use exact occurrence IDs from manufacturing_parts, including each requested copy. No export, slicing, printer connection or order."""
        data = snapshot(request, read_printer=False)
        chosen = set(occurrences)
        if not chosen or len(chosen) != len(occurrences) or len(chosen) > 4096:
            raise ValueError("Select one to 4096 distinct CAD occurrences.")
        parts = []
        for row in data["items"]:
            if row["id"].startswith("part:"):
                copies = [key for key in row["occurrences"] if key in chosen]
                if copies:
                    parts.append({"name": row["item"], "copies": copies})
        if {key for p in parts for key in p["copies"]} != chosen:
            raise ValueError("Use exact modeled occurrences from manufacturing_parts.")
        return {
            "run": data["run"],
            "revision": data["revision"],
            "process": process,
            "parts": parts,
        }

    @server.tool()
    def manufacturing_review(
        part: str, cutting_rates: CuttingRates | None = None
    ) -> dict[str, object]:
        """Measure the solid and check flat-cut feasibility. Family-based sourcing scenarios are in cents. For a laser or waterjet comparison supply explicit USD cutting_rates. These replace inferred routes. No quotes."""
        data = snapshot(request, read_printer=False)
        choice = Choice(part=part, process="supplier")
        row = next((r for r in data["items"] if r["id"] == part), None)
        if not row:
            raise ValueError("Pick a modeled part.")
        root, manifest = stored_result(request.run)

        from .production import production_plan

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "files").mkdir()
            measured = part_job(
                folder,
                root,
                manifest,
                data | {"project": request.project},
                choice,
                row,
                review=True,
            )
        plan = production_plan(root, manifest, [row])
        if cutting_rates is not None:
            return {
                "measurements": measured,
                "grams": plan["parts"][0]["grams"],
                "cutting_scenario": cutting_scenario(measured, row["quantity"], cutting_rates),
                "check": CHECKS[cutting_rates.process],
            }
        return {
            "measurements": measured,
            "current": plan["parts"][0],
            "process_checks": CHECKS,
            "scope": plan["scope"],
            "assumptions": plan["assumptions"],
        }

    @server.tool()
    def manufacturing_export(choice: Choice) -> dict[str, object]:
        """Generate local file cards in chat for this exact version. Supply part:ID from manufacturing_parts and process, or bom alone. Use only confirmed material, finish and tolerance text. Geometry only, no machine code."""
        return export_manufacturing_files(Export(**request.model_dump(), choice=choice))
