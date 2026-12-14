"""Independently reopen the STEP, PDF, DXF and tabular files of the mechanical suite."""

import argparse
import csv
import json
import math
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import ezdxf
import gmsh
import numpy as np
from scipy.optimize import linear_sum_assignment

from examples.project_setup import verified_file
from mccad.packages import sha


def reopen_step(path):
    gmsh.clear()
    gmsh.model.add(path.stem)
    occ = gmsh.model.occ
    entities = occ.importShapes(str(path), highestDimOnly=True)
    occ.synchronize()
    solids = [entry for entry in entities if entry[0] == 3]
    if not solids or len(set(solids)) != len(solids):
        raise ValueError(f"{path.name}: STEP readback did not return distinct solids")
    centers = np.asarray([occ.getCenterOfMass(*entry) for entry in solids])
    volumes = np.asarray([occ.getMass(*entry) for entry in solids])
    if not np.isfinite(centers).all() or not (np.isfinite(volumes) & (volumes > 0)).all():
        raise ValueError(f"{path.name}: invalid readback volume or placement")
    return centers, volumes


def check_assembly(path, properties, plan):
    centers, volumes = reopen_step(path)
    occurrences = list(properties["occurrences"].values())
    expected = np.asarray([row["center_mm"] for row in occurrences])
    parts = plan["model"]["parts"]
    expected_volume = np.asarray(
        [row["mass_g"] * 1e6 / parts[row["part"]]["density_kg_m3"] for row in occurrences]
    )
    if len(volumes) != len(occurrences):
        raise ValueError(
            f"{path.name}: {len(volumes)} reopened solids for {len(occurrences)} occurrences"
        )
    position = np.linalg.norm(centers[:, None] - expected[None, :], axis=2)
    volume_error = np.abs(volumes[:, None] / expected_volume[None, :] - 1)
    measured, matched = linear_sum_assignment(position / 1e-3 + volume_error / 1e-5)
    position_error, relative_error = position[measured, matched], volume_error[measured, matched]
    if position_error.max() > 1e-3 or relative_error.max() > 1e-5:
        raise ValueError(f"{path.name}: solid readback exceeded position or volume limits")
    return {
        "solids": len(volumes),
        "max_center_error_mm": float(position_error.max()),
        "max_relative_volume_error": float(relative_error.max()),
        "volume_mm3": float(volumes.sum()),
    }


def check_part(path, part, properties, plan):
    _, volumes = reopen_step(path)
    density = plan["model"]["parts"][part]["density_kg_m3"]
    occurrences = [row for row in properties["occurrences"].values() if row["part"] == part]
    if (
        len(volumes) != 1
        or not occurrences
        or not all(
            math.isclose(volumes[0], row["mass_g"] * 1e6 / density, rel_tol=1e-5)
            for row in occurrences
        )
    ):
        raise ValueError(f"{path.name}: exported part disagrees with its placed instances")
    return {"solids": 1, "volume_mm3": float(volumes[0])}


def check_document(path):
    if path.suffix == ".dxf":
        document = ezdxf.readfile(str(path))
        if document.audit().errors or not document.modelspace():
            raise ValueError(f"{path.name}: empty or invalid DXF")
        return {"entities": len(document.modelspace()), "insunits": document.units}
    if path.suffix == ".pdf":
        with TemporaryDirectory() as folder:
            subprocess.run(
                ["pdftoppm", "-scale-to", "320", "-png", str(path), str(Path(folder) / "sheet")],
                check=True,
                timeout=120,
                capture_output=True,
            )
            pages = list(Path(folder).glob("sheet-*.png"))
        if not pages:
            raise ValueError(f"{path.name}: Poppler did not render any pages")
        return {"pages_rendered": len(pages)}
    with path.open(newline="", encoding="utf-8") as text:
        reader = csv.DictReader(text)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError(f"{path.name}: missing or ambiguous CSV headers")
        rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError(f"{path.name}: an inconsistent CSV row")
    return {"columns": len(reader.fieldnames), "rows": len(rows)}


def check_case(out, case):
    name = case["project"]
    work = out / name / "author"
    bundle = case["final"]
    plan = json.loads(verified_file(work, bundle, "plan.json").read_text())
    properties = json.loads(verified_file(work, bundle, "properties.json").read_text())
    assembly = check_assembly(verified_file(work, bundle, "assembly.step"), properties, plan)
    parts = {
        part: check_part(verified_file(work, bundle, f"part-{part}.step"), part, properties, plan)
        for part in plan["model"]["parts"]
    }
    optional = out / name / "review.json"
    reviews = [bundle] + (
        json.loads(optional.read_text())["artifacts"] if optional.is_file() else []
    )
    documents = {}
    for review in reviews:
        for filename, checksum in review["sha256"].items():
            if Path(filename).suffix in {".csv", ".pdf", ".dxf"}:
                path = verified_file(work, review, filename)
                documents[f"{review['run']}/{filename}"] = {
                    "sha256": checksum,
                    **check_document(path),
                }
    return {
        "revision": bundle["revision"],
        "assembly": assembly,
        "part_definitions": parts,
        "documents": documents,
        "reopened_native": case["reopened"],
    }


def readback(out):
    cases = json.loads((out / "replay.json").read_text())
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        results = {}
        for case in cases:
            name = case["project"]
            results[name] = check_case(out, case)
            print(name, len(results[name]["part_definitions"]), flush=True)
    finally:
        gmsh.finalize()
    report = {"step_reader": f"Gmsh {gmsh.__version__}", "cases": results}
    (out / "readback.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def package(out, report):
    cases = json.loads((out / "replay.json").read_text())
    typed = json.loads((out / "typed-replay.json").read_text())
    fixture = json.loads((out / "probe-fixture/review.json").read_text())
    reference = json.loads((out / "reference-review.json").read_text())["changed_face"]
    verified = report["cases"]
    shapes = [value for case in verified.values() for value in case["part_definitions"].values()]
    summary = {
        "counts": {
            "assemblies": len(cases),
            "part_definition_files": len(shapes),
            "distinct_part_volumes_at_0_001_mm3": len(
                {round(item["volume_mm3"], 3) for item in shapes}
            ),
            "placed_solids": sum(case["assembly"]["solids"] for case in verified.values()),
            "atomic_frc_typed_edits": len(typed["operations"]),
        },
        "readback": report,
        "typed_frc_edit": {key: typed[key] for key in ("revision", "matches_synthesis_geometry")},
        "diagnostics": {
            "interference": next(
                case["fit_diagnostic"] for case in cases if case["project"] == "probe-fixture"
            ),
            "unsupported": next(
                case["unsupported_diagnostic"]
                for case in cases
                if case["project"] == "probe-fixture"
            ),
            "ambiguous_reference": reference,
            **{key: fixture[key] for key in ("stock", "tolerance", "stale_revision")},
        },
    }
    evidence = out / "mechanical-gate-report.json"
    evidence.write_text(json.dumps(summary, indent=2) + "\n")
    keep = {".step", ".glb", ".pdf", ".csv", ".dxf", ".mccad"}
    files = {evidence.name: evidence, "typed-replay.json": out / "typed-replay.json"}
    for case in cases:
        project = case["project"]
        author = out / project / "author"
        bundle = case["final"]
        files[f"{project}/project.mccad"] = author / "v2" / case["archive"] / case["archive_file"]
        if sha(files[f"{project}/project.mccad"]) != case["reopened"]["archive_sha256"]:
            raise ValueError(f"{project}: the checked project archive changed")
        for filename in bundle["sha256"]:
            if Path(filename).suffix in keep:
                files[f"{project}/cad/{filename}"] = verified_file(author, bundle, filename)
        review_path = out / project / "review.json"
        if review_path.is_file():
            review = json.loads(review_path.read_text())
            for inspection in review["artifacts"]:
                for filename in inspection["sha256"]:
                    if Path(filename).suffix in {".pdf", ".csv", ".dxf"}:
                        files[f"{project}/review/{inspection['run']}/{filename}"] = verified_file(
                            author, inspection, filename
                        )
            files[f"{project}/cad/assembly.glb"] = verified_file(
                author, review["viewer"], "assembly.glb"
            )
    with ZipFile(out / "mechanical-cad-suite.zip", "w", ZIP_DEFLATED, compresslevel=5) as archive:
        for name, path in sorted(files.items()):
            archive.write(path, name)
        archive.writestr(
            "sha256.json",
            json.dumps({name: sha(path) for name, path in sorted(files.items())}, indent=2) + "\n",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--package", action="store_true")
    args = parser.parse_args()
    out = args.workspace.resolve()
    report = readback(out)
    if args.package:
        package(out, report)
