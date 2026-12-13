"""Neutral equipment envelopes for the Studio Display demo. No vendor CAD is implied."""

import json
import sys
from pathlib import Path

import cadquery as cq

from examples.film.evidence import edges
from mccad.packages import save
from mccad.solids import collisions, extents, readback

RESULTS = Path(__file__).parent / "stand" / "results"


def scene(root, results=RESULTS):
    root.mkdir(parents=True, exist_ok=True)
    data = json.loads((results / "comparison.json").read_text())
    outlines = {}
    for key, file in [
        ("winner", "winner"),
        ("panel", "panel"),
        ("round", "round"),
        ("low", "rejected-140mm"),
    ]:
        solids = cq.importers.importStep(str(results / f"{file}.step")).solids().vals()
        assert len(solids) == 3
        deck = max(solids, key=lambda s: extents(s)[3] - extents(s)[0])
        left, right = sorted((s for s in solids if s is not deck), key=lambda s: s.Center().x)
        parts = {"left": left, "right": right, "deck": deck}
        h = extents(deck)[5]
        if key != "low":
            assert [extents(deck)[3], extents(deck)[4], h] == [660, 200, 170]
        for name, shape in parts.items():
            cq.exporters.export(shape, str(root / f"{key}-{name}.stl"))
        if key == "winner":
            outlines = {k: edges(v) for k, v in parts.items()}
        if key not in ("winner", "low"):
            continue

        def box(w, d, height, y, z):
            return cq.Solid.makeBox(w, d, height, (330 - w / 2, y, z))

        # Assume centered devices and 50 mm between the laptop and the riser's front.
        proxy = {
            "foot": box(245, 168, 6, 16, h),
            "post": box(106, 18, 206, 111, h + 6),
            "neck": box(92, 44, 48, 67, h + 164),
            "display": box(623, 30, 362, 37, h + 116),
            "glass": box(595, 1, 334, 36, h + 130),
            "laptop": box(355.7, 248.1, 16.8, -298.1, 0),
            "lid": box(355.7, 5, 248.1, -55, 16.8),
            "screen": box(341, 1, 226, -56, 28),
        }
        for k, v in proxy.items():
            cq.exporters.export(v, str(root / f"{key}-{k}.stl"))
        combined = parts | proxy
        if collisions(combined):
            raise ValueError("unexpected overlap in reference scene")
        assembly = cq.Assembly(name="illustrative_fit")
        for k, v in combined.items():
            assembly.add(v, name=k if k in parts else "proxy_" + k)
        path = results / f"{key}-fit.step"
        assembly.export(str(path))
        checked = readback(path, combined)
        gap = extents(checked["display"])[2] - extents(checked["lid"])[5]
        expected = data["rejected" if key == "low" else "exports"]
        assert (
            abs(
                gap
                - (
                    expected["nominal_gap_mm"]
                    if key == "low"
                    else expected[key]["fit"]["nominal_gap_mm"]
                )
            )
            < 1e-5
        )
        print(key, "nominal projection gap", gap, "mm")
    save(root, "outlines.json", outlines)


if __name__ == "__main__":
    scene(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else RESULTS)
