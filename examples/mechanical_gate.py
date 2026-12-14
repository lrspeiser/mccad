"""Replay five mechanical CAD assemblies from editable briefs through MCP."""

import argparse
import asyncio
import base64
import json
from pathlib import Path

from examples.formed_fixture import fixture
from examples.project_setup import verified_file
from examples.project_transfer import workspace
from mccad.packages import sha

ROOT = Path(__file__).resolve().parent
STAND = ROOT / "stand/studio.json"
ROBOT = ROOT / "robot-trial/practice.json"
CHUNK = 46080


async def inspect(call, bundle):
    members = await call("artifact_manifest", {"handle": bundle["handle"]})
    if members["revision"] != bundle["revision"]:
        raise ValueError("Artifact inventory must identify the selected revision")
    files = {row["name"]: row["sha256"] for row in members["files"]}
    if files != bundle["sha256"]:
        raise ValueError("Artifact inventory must match the signed build hashes")
    return {key: bundle[key] for key in ("run", "revision", "sha256")}


async def preview(call, project, key, **changes):
    return await call("change_preview", {"project": project, "key": key, **changes})


async def accept(call, project, draft):
    if not draft["can_commit"]:
        raise ValueError(f"{project}: {draft['issues']}")
    return await call(
        "change_commit",
        {
            "project": project,
            "revision": draft["revision"],
            "preview": draft["handle"],
        },
    )


def length(value):
    return {"value": value, "unit": "mm"}


def place(name, xyz):
    return {"op": "occurrence.place", "id": name, "origin_mm": xyz}


def dimension(name, dimension_name, value, *, section=None):
    return {
        "op": "feature.dimension",
        "id": name,
        "dimension": dimension_name,
        "value": length(value),
        "section": section,
    }


async def enclosure(call, project):
    initial = await preview(call, project, "enclosure", source={"kind": "enclosure.v1"})
    await accept(call, project, initial)
    changes = {
        "width_mm": 94,
        "depth_mm": 58,
        "height_mm": 22,
        "wall_mm": 2.2,
        "port_x_mm": 33,
        "clearance_mm": 0.65,
    }
    edits = [
        {"op": "parameter.set", "id": name, "value": length(value)}
        for name, value in changes.items()
    ]
    revised = await preview(
        call, project, "update-board-envelope", base=initial["revision"], operations=edits
    )
    accepted = await accept(call, project, revised)
    for name, value in changes.items():
        if accepted["source"][name] != value:
            raise ValueError(f"The enclosure edit did not reproduce {name}")
    return initial, revised, {"typed_edits": edits}


async def fixture_case(call, project):
    initial = await preview(call, project, "locate-probe-and-guide", source=fixture())
    await accept(call, project, initial)
    extra = [place("guide", [27, 22, 8])]
    clash = await preview(
        call, project, "oversize-guide", base=initial["revision"], operations=extra
    )
    if clash["can_commit"] or not any(x["code"] == "SOLID_INTERFERENCE" for x in clash["issues"]):
        raise ValueError("The oversize probe guide must block approval")
    fit_issue = await call("issue_list", {"handle": clash["handle"]})
    ops = [
        dimension("base", "height", 9),
        place("seat", [27, 22, 9]),
        place("guide", [27, 22, 9]),
        place("tube", [52, 14, 13]),
        place("tab", [30, 36, 9]),
        dimension("tab", "width", 21),
        dimension("guide", "radius", 3.75, section=1),
        dimension("guide", "radius", 3.75, section=2),
        dimension("tube", "radius", 2.7),
    ]
    revised = await preview(
        call, project, "fit-guide-and-revise-base", base=initial["revision"], operations=ops
    )
    await accept(call, project, revised)
    unsupported = await call(
        "feature_plan",
        {
            "project": project,
            "key": "unsupported-dimension",
            "base": revised["revision"],
            "operations": [dimension("guide", "offset", 2)],
        },
    )
    if unsupported["status"] != "invalid" or "FEATURE_DIMENSION" not in unsupported["diagnostic"]:
        raise ValueError("Unsupported guide dimension was not diagnosed")
    return (
        initial,
        revised,
        {
            "typed_edits": ops,
            "clash": await inspect(call, clash),
            "fit_diagnostic": fit_issue,
            "unsupported_diagnostic": unsupported,
        },
    )


async def synthesize(call, project, template, updates, initial_overrides=None):
    request = json.loads(template.read_text()) | {"project": project}
    brief = request["requirement"] | (initial_overrides or {})
    first = await call("design_synthesize", request | {"requirement": brief})
    if first["outcome"] != "selected":
        raise ValueError(f"{project}: original brief failed: {first['outcome']}")
    initial = first["bundle"]
    revised_brief = brief | updates
    if "payload" in updates:
        revised_brief["payload"] = brief["payload"] | updates["payload"]
    last = await call(
        "design_synthesize", request | {"base": initial["revision"], "requirement": revised_brief}
    )
    if last["outcome"] != "selected":
        raise ValueError(f"{project}: revised brief failed: {last['outcome']}")
    return initial, last["bundle"], {"initial_brief": brief, "revised_brief": revised_brief}


def design_delta(work, a, b):
    def plan(bundle):
        return json.loads(verified_file(work, bundle, "plan.json").read_text())

    before, after = (plan(bundle) for bundle in (a, b))
    result = {}
    for name, left, right in (
        ("feature", before["model"]["features"], after["model"]["features"]),
        ("occurrence", before["model"]["occurrences"], after["model"]["occurrences"]),
        ("placement", before["placements"], after["placements"]),
    ):
        result[name] = [
            key for key in sorted(left.keys() | right.keys()) if left.get(key) != right.get(key)
        ]
    return result


async def replay_robot_operations(out, robot):
    work = out / robot["project"] / "author"
    before, after = (
        json.loads(verified_file(work, robot[stage], "plan.json").read_text())["model"]
        for stage in ("initial", "final")
    )
    changes = []
    for name, feature in after["features"].items():
        if before["features"][name] != feature:
            changes.append({"op": "feature.replace", "id": name, "value": feature})
    for name, row in after["occurrences"].items():
        if before["occurrences"][name]["origin"] != row["origin"]:
            changes.append(place(name, row["origin"]))
    for name, frame in after["frames"].items():
        if before["frames"][name] != frame:
            changes.append({"op": "assembly.frame.place", "id": name, "origin_mm": frame["origin"]})

    project = "frc-typed-replay"
    async with workspace(out / project, None) as call:
        draft = await preview(
            call, project, "copy-initial-geometry", source={"kind": "custom.v1", "graph": before}
        )
        await accept(call, project, draft)
        proposal = await preview(
            call, project, "change-chassis-atomically", base=draft["revision"], operations=changes
        )
        accepted = await accept(call, project, proposal)
        if accepted["source"]["graph"] != after:
            raise ValueError("The general edit commands must reproduce the full revised CAD graph")
        artifact = await inspect(call, proposal)
    return {
        "project": project,
        **artifact,
        "operations": changes,
        "matches_synthesis_geometry": True,
    }


async def restore(out, native, project, revision):
    data = native.read_bytes()
    source = {"format": "mccad", "size": len(data), "sha256": sha(native)}
    async with workspace(out, None) as call:
        for offset in range(0, len(data), CHUNK):
            await call(
                "artifact_register",
                source
                | {
                    "offset": offset,
                    "data_base64": base64.b64encode(data[offset : offset + CHUNK]).decode(),
                },
            )
        imported = await call("project_import", source)
        if imported["head"] != revision:
            raise ValueError(f"{project}: archive head differs from accepted revision")
        opened = await call("project_open", {"project": project, "revision": revision})
        return {
            "revision": opened["revision"],
            "model_sha256": opened["model_sha256"],
            "archive_sha256": source["sha256"],
            "history_count": imported["revision_count"],
        }


async def run_case(root, project, workflow, *args):
    location = root / project
    work = location / "author"
    async with workspace(work, None) as call:
        first, final, extra = await workflow(call, project, *args)
        pin = {"project": project, "revision": final["revision"]}
        head = await call("project_open", {"project": project})
        if head["revision"] != pin["revision"] or final["interference_count"]:
            raise ValueError(f"{project}: accepted head differs or has unresolved interference")
        archive = await call("project_bundle", pin)
        initial = await inspect(call, first)
        selected = await inspect(call, final)
    native = verified_file(work, archive, archive["name"])
    reopened = await restore(location / "restore", native, project, selected["revision"])
    if head["model_sha256"] != reopened["model_sha256"]:
        raise ValueError(f"{project}: restored source differs from the selected model")
    result = {
        "project": project,
        "initial": initial,
        "final": selected,
        "reopened": reopened,
        "archive": archive["run"],
        "archive_file": archive["name"],
        "design_delta": design_delta(work, initial, selected),
        **extra,
    }
    (location / "trace.json").write_text(json.dumps(result, indent=2) + "\n")
    print(project, selected["revision"], flush=True)
    return result


async def run(out):
    out.mkdir(parents=True, exist_ok=False)
    monitor = {
        "display_width_mm": 670,
        "display_depth_mm": 195,
        "laptop_top_mm": 280,
        "max_mass_g": 6500,
    }
    robot = {
        "min_width_in": 27,
        "min_depth_in": 27.5,
        "max_mass_g": 36000,
        "payload": {"max_sag_mm": 0.35},
    }
    return await asyncio.gather(
        run_case(out, "instrument-enclosure", enclosure),
        run_case(
            out,
            "round-display-mount",
            synthesize,
            STAND,
            monitor,
            {"style": "round", "wood": "ash"},
        ),
        run_case(
            out,
            "panel-display-mount",
            synthesize,
            STAND,
            monitor,
            {"style": "panel", "wood": "maple"},
        ),
        run_case(out, "probe-fixture", fixture_case),
        run_case(out, "frc-cargo", synthesize, ROBOT, robot),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result_file = args.output / "replay.json"
    results = asyncio.run(run(args.output.resolve()))
    result_file.write_text(json.dumps(results, indent=2) + "\n")
    robot = next(item for item in results if item["project"] == "frc-cargo")
    edits = asyncio.run(replay_robot_operations(args.output.resolve(), robot))
    (args.output / "typed-replay.json").write_text(json.dumps(edits, indent=2) + "\n")
