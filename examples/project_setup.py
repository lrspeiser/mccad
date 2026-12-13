"""Start from empty, revise a requirement and measure both fixture STEP files."""

import argparse
import asyncio
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import cadquery as cq

from examples.project_transfer import fixture, intent, width, workspace
from examples.viewer_review import compact
from mccad.packages import sha

PROJECT = "service-fixture"


def verified_file(workspace, artifact, name):
    path = workspace / "v2" / artifact["run"] / name
    if sha(path) != artifact["sha256"][name]:
        raise ValueError(f"{name} differs from its recorded manifest")
    return path


def read_step(path):
    solids = cq.importers.importStep(str(path)).solids().vals()
    if len(solids) != 2 or not all(solid.isValid() for solid in solids):
        raise ValueError("Expected two valid mounting plates on STEP readback")
    return solids[0].distance(solids[1])


async def run(out, app):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty demonstration workspace")
    async with workspace(out, app) as call:
        capabilities = await call("workspace_capabilities", {})
        assert {"project_create", "requirements_update"} <= capabilities["tools"].keys()

        async def accept(draft):
            return await call(
                "change_commit",
                {"project": PROJECT, "revision": draft["revision"], "preview": draft["handle"]},
            )

        metadata = intent()
        service_gap = metadata["requirements"]["service_gap"]
        service_gap["target"]["value"] = 8
        created = await call(
            "project_create", {"project": PROJECT, "key": "start", "metadata": metadata}
        )
        updated_gap = service_gap | {"priority": "required", "target": {"value": 12, "unit": "mm"}}
        draft = await call(
            "requirements_update",
            {
                "project": PROJECT,
                "key": "tool-access",
                "base": created["revision"],
                "set": {"service_gap": updated_gap},
            },
        )
        assert draft["geometry"] == "empty" and draft["solids"] == 0
        assert "assembly.step" not in draft["sha256"] and "assembly.glb" not in draft["sha256"]
        approved = await accept(draft)

        source = fixture()
        source["graph"]["features"]["outline"]["size"][0] = 66
        first = await call(
            "change_preview",
            {"project": PROJECT, "base": approved["revision"], "key": "first", "source": source},
        )
        await accept(first)
        fixed = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "fix-gap",
                "base": first["revision"],
                "operations": [width(60)],
            },
        )
        final = await accept(fixed)
        pinned = {"project": PROJECT, "revision": final["revision"]}
        requirement = (await call("requirements_read", pinned))["requirements"]["service_gap"]
        assert requirement == updated_gap
        exported = await call("revision_build", pinned)
        portable = await call("project_bundle", pinned)
        history = await call("revision_list", pinned)
        assert [row["revision"] for row in history["history"]] == [
            final["revision"],
            first["revision"],
            approved["revision"],
            created["revision"],
        ]
    initial_step = verified_file(out, first, "assembly.step")
    final_step = verified_file(out, exported, "assembly.step")
    first_gap = read_step(initial_step)
    final_gap = read_step(final_step)
    minimum = requirement["target"]["value"]
    assert abs(first_gap - 9) < 1e-6 and abs(final_gap - 15) < 1e-6
    assert first_gap < minimum <= final_gap
    trace = {
        "created": created,
        "requirements_preview": compact(draft),
        "initial": compact(first) | {"clearance_mm": first_gap},
        "final": compact(exported) | {"clearance_mm": final_gap},
        "project_archive": compact(portable),
        "requirement": requirement,
        "history": history["history"],
    }
    evidence = out / "project-setup-evidence.json"
    evidence.write_text(json.dumps(trace, indent=2) + "\n")
    blank_native = verified_file(out, portable, portable["name"])
    with ZipFile(out / "project-setup-fixture.zip", "w", ZIP_DEFLATED) as archive:
        archive.write(initial_step, "fixture-before.step")
        archive.write(final_step, "fixture-accepted.step")
        archive.write(blank_native, "service-fixture.mccad")
        archive.write(evidence, evidence.name)
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--app")
    args = parser.parse_args()
    result = asyncio.run(run(args.output.resolve(), args.app))
    print(result["final"]["revision"], result["final"]["clearance_mm"])
