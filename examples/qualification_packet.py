"""Assemble the review packet and bind every file with a digest."""

import argparse
import csv
import json
import shutil
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import ezdxf

from mccad.packages import sha

REPO = Path(__file__).resolve().parents[1]


def sheet(path, headers, rows):
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)


def package(cassette, simulated, native, output):
    output.mkdir(parents=True, exist_ok=True)
    report = json.loads((cassette / "cassette-review.json").read_text())
    assert report["solid_parts"] == len(list(cassette.glob("*.step"))) - 1
    for drawing in cassette.glob("*.dxf"):
        doc = ezdxf.readfile(drawing)
        if not len(doc.modelspace()) or doc.audit().errors:
            raise ValueError(f"generated drawing failed verification: {drawing.name}")
    sheet(
        cassette / "vendor-review.csv",
        ["qty", "item", "candidate_model", "supplier_reference", "review"],
        [
            [
                4,
                "10 x 19 x 5 mm sealed bearing",
                "NSK 6800DD",
                "https://www.nsk.com/engineering/6800dd-dgbb-sr.html",
                "Verify fit, load, installation and stock",
            ],
            [
                4,
                "Split shaft collar, 10 mm bore",
                "",
                "https://www.mcmaster.com/products/machinable-shaft-collars/",
                "Find a part matching the available envelope",
            ],
            [
                1,
                "Continuous belt, 78 mm nominal width",
                "",
                "",
                "Confirm length and tension after drum and backing selection",
            ],
            [
                1,
                "Drive motor and shaft connection",
                "",
                "",
                "Confirm motor flange, torque and speed through measurement",
            ],
            [
                4,
                "M4 hanger attachment hardware",
                "",
                "",
                "Verify grip, access and retention against chassis survey",
            ],
        ],
    )
    sheet(
        cassette / "dimension-review.csv",
        ["part", "feature", "dimension_mm", "basis"],
        [
            ["low and high plates", "Thickness", 6, "Prototype CAD"],
            [
                "low and high plates",
                "Drive bearing seat envelope",
                19,
                "CAD only, no fit class released",
            ],
            ["low and high plates", "Idler take-up slot width", 22.8, "CAD envelope"],
            ["low and high plates", "Idler take-up span along shaft center", 6, "±3 mm in CAD"],
            [
                "low and high plates",
                "M4 screw clearance hole",
                4.5,
                "Verify grip and receiving boss",
            ],
            ["drums", "Shaft envelope diameter", 10, "Prototype CAD"],
            ["drums", "Outside diameter", 42, "Prototype CAD"],
            ["guide", "Guide endpoint X", 209.55, "Imported robot coordinates"],
        ],
    )
    reference = REPO / "examples" / "qualification"
    files = {
        p.name: p
        for p in [
            reference / "protocol.json",
            REPO / "docs" / "mixtape-status.md",
            REPO / "docs" / "mixtape-qualification.md",
            REPO / "examples" / "milestones" / "15-mixtape-qualification.mp4",
        ]
    }
    for prefix, folder in [
        ("cassette", cassette),
        ("simulation", simulated),
        ("evidence", reference / "results"),
        ("measurements", reference / "measurements"),
    ]:
        files.update({f"{prefix}/{f.name}": f for f in folder.iterdir() if f.is_file()})
    if native:
        dest = output / "native-references"
        dest.mkdir(exist_ok=True)
        for direction in ("front", "right", "top"):
            path = dest / f"{direction}-onshape.png"
            shutil.copy2(native / f"native-{direction}-mask.png", path)
            files[f"native-references/{path.name}"] = path
    working = output / "mixtape-qualification-package.tmp"
    target = output / "mixtape-qualification-package.zip"
    with ZipFile(working, "w", ZIP_DEFLATED, compresslevel=5) as archive:
        for key, path in sorted(files.items()):
            archive.write(path, key)
        archive.writestr(
            "SHA256SUMS", "".join(f"{sha(path)}  {key}\n" for key, path in sorted(files.items()))
        )
    with ZipFile(working) as check:
        if check.testzip() or len(check.namelist()) != len(files) + 1:
            raise ValueError("review archive failed readback")
    working.replace(target)
    for path in [
        REPO / "docs" / "mixtape-status.md",
        REPO / "docs" / "mixtape-qualification.md",
        reference / "results" / "task-status.csv",
        reference / "results" / "release-gate.json",
        reference / "results" / "native-mask-comparison.png",
        reference / "results" / "cassette-fit-summary.json",
        reference / "results" / "cassette-ball-clearance.json",
        cassette / "cassette.step",
        REPO / "examples" / "milestones" / "15-mixtape-qualification.mp4",
    ]:
        shutil.copy2(path, output / path.name)
    print("verified", len(files) + 1, "entries", target.stat().st_size)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("cassette", type=Path)
    p.add_argument("simulation", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--native", type=Path)
    options = p.parse_args()
    package(options.cassette, options.simulation, options.native, options.output)
