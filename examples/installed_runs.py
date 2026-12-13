"""Replay both installed-system examples and measure coupling to the thermal margin."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from mccad.packages import save, sha
from mccad.revisions import Read, read
from mccad.synthesis import Synthesize, synthesize

BASE = Path(__file__).parent / "installed"


def fixture(destination, root, name):
    path = destination / f"{name}.zip"
    manifest = json.loads((root / "manifest.json").read_text())
    with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for member in sorted(root.iterdir()):
            if member.name != "manifest.json" and sha(member) != manifest["sha256"][member.name]:
                raise ValueError("bundle changed")
            archive.write(member, member.name)
            if member.name in ("assembly.svg", "buy.csv", "make.csv", "drill.csv"):
                (destination / f"{name}-{member.name}").write_bytes(member.read_bytes())
    return sha(path)


def compare(name, temp, destination):
    job = json.loads((BASE / f"{name}.json").read_text())
    nominal = job["requirement"] | {"thermal_reserve_c": 0}
    output = {}
    previous = None
    for label, request in [("nominal", job | {"requirement": nominal}), ("reserved", job)]:
        if previous:
            request = request | {"base": previous}
        result = synthesize(Synthesize.model_validate(request))
        if result["outcome"] != "selected":
            raise RuntimeError(result["outcome"])
        package = result["bundle"]
        root = Path(temp) / "v2" / package["run"]
        record = read(Read(project=request["project"], revision=package["revision"]))
        assert record["parent"] == previous
        source = record["source"]
        panel = json.loads((root / "layout.json").read_text())
        metrics = {
            "revision": record["revision"],
            "evaluated": result["screen"]["evaluated"],
            "screen_passed": result["screen"]["screen_passed"],
            "thermal_reserve_c": source["thermal_reserve_c"],
            "housing_mm": [source["housing"][k + "_mm"] for k in ("width", "depth", "height")],
            "channel_count": source["site"]["channels"],
            "mass_g": package["mass_g"],
            "solids": package["solids"],
            "surface_c": package["surface_c"],
            "sense_v": package["spice"]["sense_v"],
            "screw_mm": source["bolt_mm"],
            "listed_batch_usd_cents": package["installation"]["listed_usd_cents"],
            "plate_xy_mm": [[h["x_mm"], h["y_mm"]] for h in panel["holes"]],
        }
        output[label] = metrics
        if label == "reserved":
            assert "part.plate" in record["changed"]
            assert output["nominal"]["plate_xy_mm"][:4] == metrics["plate_xy_mm"][:4]
            assert output["nominal"]["plate_xy_mm"][4:] != metrics["plate_xy_mm"][4:]
            metrics["changed"] = record["changed"]
            metrics["archive_sha256"] = fixture(destination, root, name)
        previous = record["revision"]
        print(name, label, metrics["mass_g"], metrics["surface_c"], flush=True)
    constrained = job["requirement"] | {"site": job["requirement"]["site"] | {"max_below_mm": 2}}
    failure = synthesize(
        Synthesize.model_validate(job | {"base": previous, "requirement": constrained})
    )
    assert failure["outcome"] == "no_screen_match" and failure["bundle"] is None
    assert read(Read(project=job["project"]))["revision"] == previous
    output["underside_2mm"] = failure["screen"]["rejected_by"]
    return output


def rebuild(destination):
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp, patch.dict(os.environ, MCCAD_OUT=temp):
        save(
            destination,
            "comparison.json",
            {key: compare(key, temp, destination) for key in ("robot", "lab")},
        )


if __name__ == "__main__":
    rebuild(Path("out/installed-examples"))
