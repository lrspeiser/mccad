"""Combine the pinned robot, modified tray, and audited cassette in a review STEP."""

import argparse
import json
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

import cadquery as cq
import numpy as np

from examples.qualification_mechanical import collisions
from mccad.broadphase import candidates
from mccad.exchange import review_color
from mccad.mixtape import SOURCE, WALL, removal
from mccad.packages import save, sha
from mccad.solids import extents
from mccad.step_instances import IDENTITY, groups_for, verify_instances, write_instances

TRAY = (
    "window",
    "window-return",
    "floor",
    "cheek-left",
    "cheek-right",
    "rear",
    "gate",
    "bridge",
    "web-left",
    "web-right",
)


def load_solid(file):
    shape = cq.importers.importStep(str(file)).val()
    if not shape.isValid() or len(shape.Solids()) != 1:
        raise ValueError(f"expected one valid STEP solid in {file.name}")
    return shape.Solids()[0]


def make_review(cache, chosen, cassette, output):
    tree = json.loads((cache / "tree.json").read_text())
    if tree["source"] != SOURCE:
        raise ValueError("expected the pinned Mixtape STEP")
    retained = [p for p in tree["instances"] if not removal(p) and p["id"] != WALL]
    tray = {name: load_solid(chosen / f"part-{name}.step") for name in TRAY}
    cassette_parts = {
        p.stem: load_solid(p) for p in sorted(cassette.glob("*.step")) if p.stem != "cassette"
    }
    if len(cassette_parts) != 26:
        raise ValueError("expected the audited 26-solid cassette")
    report = json.loads((cassette / "cassette-review.json").read_text())
    stock_fit = collisions(cassette_parts, retained, cache)
    print("Screening tray-to-cassette interfaces", flush=True)
    tray_hits = []
    pairs = list(product(cassette_parts.items(), tray.items()))
    for (a, first), (b, second) in pairs:
        env = np.array([extents(first), extents(second)])
        if not candidates(env[:1], env[1:]).item():
            continue
        if np.min(np.minimum(*env[:, 3:]) - np.maximum(*env[:, :3])) < 1e-5:
            continue
        overlap = abs(first.intersect(second).Volume())
        if overlap > 1e-4:
            tray_hits.append({"cassette": a, "tray": b, "overlap_mm3": overlap})
    groups = groups_for(tree)
    definitions = tree["definitions"].copy()
    shapes = {
        key: cq.Shape.importBin(str(cache / f"{key}.bin"))
        for key in {row["ref"] for row in retained}
    }
    rows = retained.copy()
    for group, label, additions in (
        ("revised-tray", "Outpace tray and wall", tray),
        ("revised-cassette", "Outpace cross-feed cassette", cassette_parts),
    ):
        groups[group] = {"name": label, "matrix": IDENTITY}
        for name, shape in additions.items():
            key = f"{group}-{name}"
            rows.append(
                {
                    "id": key,
                    "ref": key,
                    "parent": group,
                    "names": [label, name],
                    "matrix": IDENTITY,
                    "bounds": list(extents(shape)),
                }
            )
            shapes[key] = shape
            definitions[key] = {"kind": "Solid", "valid": True, "rgba": review_color(name)}
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        path = Path(temporary) / "mixtape-review.step"
        print(f"Writing nested STEP with {len(rows)} occurrences", flush=True)
        write_instances(path, rows, definitions, shapes, groups)
        print("Reopening STEP and verifying alignment", flush=True)
        checks = verify_instances(path, rows, shapes, groups)
        if checks["new_invalid_ids"]:
            raise ValueError(f"new invalid geometry: {checks['new_invalid_ids']}")
        evidence = {
            "source": tree["source"],
            "status": "review_only",
            "step_sha256": sha(path),
            "cassette_step_sha256": sha(cassette / "cassette.step"),
            "retained_stock_occurrences": len(retained),
            "revised_tray_parts": len(tray),
            "cassette_parts": len(cassette_parts),
            "selected": report["selected"]["parameters"],
            "cassette_fit_vs_stock": stock_fit,
            "cassette_fit_vs_modified_tray": tray_hits,
            "readback": checks,
        }
        save(Path(temporary), "mixtape-integrated-readback.json", evidence)
        path.replace(output / path.name)
        (Path(temporary) / "mixtape-integrated-readback.json").replace(
            output / "mixtape-integrated-readback.json"
        )
    return evidence


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for name in ("cache", "chosen", "cassette", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    make_review(args.cache, args.chosen, args.cassette, args.output)
