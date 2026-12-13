"""Compare named configurations of an editable two-plate sensor fixture over MCP."""

import argparse
import asyncio
import base64
import json
import math
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import cadquery as cq

from examples.project_setup import verified_file
from examples.project_transfer import fixture, intent, workspace
from examples.viewer_review import compact

PROJECT = "configured-sensor-fixture"


def matching_plates():
    source = fixture()
    graph = source["graph"]
    graph["features"].update(
        rear_outline=graph["features"]["outline"].copy(),
        rear_hole_one=graph["features"]["hole_one"] | {"stock": "rear_outline"},
        rear_finished=graph["features"]["finished"] | {"stock": "rear_hole_one"},
    )
    graph["parts"]["rear_plate"] = graph["parts"]["plate"] | {"body": "rear_finished"}
    graph["occurrences"]["rear"]["part"] = "rear_plate"
    return source


def settings():
    return {
        "parameters": {"plate_width": {"value": 48, "unit": "mm"}},
        "parameter_bindings": {
            feature: {
                "parameter": "plate_width",
                "op": "sketch.dimension",
                "feature": feature,
                "dimension": "width",
            }
            for feature in ("outline", "rear_outline")
        },
        "configurations": {
            name: {"overrides": {"plate_width": {"value": number, "unit": unit}}}
            for name, number, unit in (
                ("stock", 2, "in"),
                ("service", 60, "mm"),
                ("wide", 80, "mm"),
            )
        },
    }


def measure(path):
    solids = cq.importers.importStep(str(path)).solids().vals()
    if len(solids) != 2 or not all(solid.isValid() for solid in solids):
        raise ValueError("Expected two valid mounting plates on STEP readback")
    return {
        "widths_mm": [solid.BoundingBox().xlen for solid in solids],
        "gap_mm": solids[0].distance(solids[1]),
    }


async def run(out):
    out.mkdir(parents=True, exist_ok=False)
    author = out / "author"
    async with workspace(author, None) as call:

        async def accept(draft):
            return await call(
                "change_commit",
                {
                    "project": PROJECT,
                    "revision": draft["revision"],
                    "preview": draft["handle"],
                },
            )

        blank = await call(
            "project_create", {"project": PROJECT, "key": "blank", "metadata": intent()}
        )
        initial = await call(
            "change_preview",
            {
                "project": PROJECT,
                "base": blank["revision"],
                "key": "first-plates",
                "source": matching_plates(),
            },
        )
        await accept(initial)
        authored = await call(
            "project_configure",
            {
                "project": PROJECT,
                "base": initial["revision"],
                "key": "bind-width",
                "settings": settings(),
            },
        )
        await accept(authored)

        variants = {}
        for name in ("stock", "service", "wide"):
            variants[name] = await call(
                "project_configure",
                {
                    "project": PROJECT,
                    "base": authored["revision"],
                    "key": f"preview-{name}",
                    "settings": {"active_configuration": name},
                },
            )
        assert variants["stock"]["can_commit"] and variants["service"]["can_commit"]
        assert variants["wide"]["issues"][0]["code"] == "SOLID_INTERFERENCE"
        assert not variants["wide"]["can_commit"]
        final = await accept(variants["service"])
        features = final["source"]["graph"]["features"]
        assert features["outline"]["size"][0] == features["rear_outline"]["size"][0] == 60
        archive = await call("project_bundle", {"project": PROJECT, "revision": final["revision"]})

    native = verified_file(author, archive, archive["name"])
    restored = out / "restored"
    async with workspace(restored, None) as call:
        data = native.read_bytes()
        source = {
            "format": "mccad",
            "size": len(data),
            "sha256": archive["sha256"][archive["name"]],
        }
        for offset in range(0, len(data), 46080):
            await call(
                "artifact_register",
                source
                | {
                    "offset": offset,
                    "data_base64": base64.b64encode(data[offset : offset + 46080]).decode(),
                },
            )
        received = await call("project_import", source)
        assert received["head"] == final["revision"]
        pin = {"project": PROJECT, "revision": received["head"]}
        opened = await call("project_open", pin)
        assert opened["metadata"]["active_configuration"] == "service"
        reopened = await call("revision_build", pin)

    measured = {
        name: measure(verified_file(author, draft, "assembly.step"))
        for name, draft in variants.items()
    }
    measured["restored"] = measure(verified_file(restored, reopened, "assembly.step"))
    for name, width, gap in (
        ("stock", 50.8, 24.2),
        ("service", 60, 15),
        ("wide", 80, 0),
        ("restored", 60, 15),
    ):
        assert math.isclose(measured[name]["gap_mm"], gap, abs_tol=1e-6)
        assert all(
            math.isclose(actual, width, abs_tol=1e-6) for actual in measured[name]["widths_mm"]
        )
    trace = {
        "initial": compact(initial),
        "parameters": settings(),
        "variants": {name: compact(candidate) for name, candidate in variants.items()},
        "accepted": final["revision"],
        "step_measurements": measured,
        "reopened": compact(reopened),
    }
    evidence = out / "configuration-evidence.json"
    evidence.write_text(json.dumps(trace, indent=2) + "\n")
    with ZipFile(out / "configuration-fixture.zip", "w", ZIP_DEFLATED) as archive:
        archive.write(native, "sensor-fixture.mccad")
        archive.write(evidence, evidence.name)
        for name, draft in variants.items():
            for filename in ("assembly.step", "assembly.glb"):
                archive.write(verified_file(author, draft, filename), f"{name}/{filename}")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(asyncio.run(run(args.output.resolve()))["accepted"])
