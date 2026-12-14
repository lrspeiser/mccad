"""Stage and accept one checked PCB, enclosure and harness revision together."""

import json
from pathlib import Path

from pydantic import model_validator

from .assembly_edit import Handle
from .brief_checks import review
from .cad_evidence import native_pin
from .change import preview
from .delivery import BundleRef, copy_checked, signed_bytes, verify_files
from .eda import (
    XY,
    BoardMove,
    ExportBoard,
    FitPlacement,
    Pinout,
    ValidateBoard,
    check_placed_board,
    eda_export,
    eda_plan,
    eda_validate,
    workdir,
)
from .harness import (
    DCModel,
    HarnessDesign,
    HarnessPlan,
    HarnessSimulation,
    harness_plan,
    simulation_export,
)
from .model_tree import feature_nodes
from .packages import publish_files, save, verified_manifest
from .project_intent import ProjectIntent
from .revisions import (
    Branch,
    Conflict,
    FeatureID,
    Key,
    Project,
    Read,
    Sha,
    Write,
    commit,
    load,
    trial_record,
)
from .study import digest
from .validation import Strict


class ElectromechanicalPlan(Strict):
    project: Project
    branch: Branch = "main"
    base: Sha
    key: Key
    fit: Handle
    connector: Pinout
    at_mm: XY
    wall: FeatureID
    opening: FeatureID
    bracket: FeatureID
    harness: HarnessDesign
    dc: DCModel
    manufacturing: bool = False

    @model_validator(mode="after")
    def same_interface(self):
        if self.connector.ref != self.harness.footprint or self.connector.side is None:
            raise ValueError(
                "Declare the connector face and use the same reference for the harness"
            )
        if self.wall == self.bracket:
            raise ValueError("The linked wall and bracket must be distinct occurrences")
        return self


def translated(origin, delta, rotation):
    # World displacement expressed in the local basis, then snapped to the native micron grid.
    return [
        round(value + sum(axis * offset for axis, offset in zip(column, delta, strict=True)), 3)
        for value, column in zip(origin, zip(*rotation, strict=True), strict=True)
    ]


IDENTITY = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def move_targets(record, request, mapping, edit):
    from cadquery import Vertex

    plan = record["plan"]
    graph = plan["model"]
    wall = graph["occurrences"].get(request.wall)
    bracket = graph["occurrences"].get(request.bracket)
    opening = graph["features"].get(request.opening)
    if record["source"]["kind"] != "custom.v1" or not wall or not bracket or not opening:
        raise ValueError("Select an existing native wall, cut tool and bracket occurrence")
    cut = graph["parts"][wall["part"]]["body"]
    cut_feature = graph["features"][cut]
    if (
        opening["op"] != "box"
        or cut_feature["op"] != "cut"
        or cut_feature["tool"] != request.opening
    ):
        raise ValueError("Use a box cutter subtracted directly from the linked wall")
    if sum(row["part"] == wall["part"] for row in graph["occurrences"].values()) != 1:
        raise ValueError("The cut wall must have one placement so other walls keep their geometry")
    linked = {f"feature.{request.opening}", f"feature.{cut}"}
    uses = {
        node["id"]
        for name, feature in graph["features"].items()
        for node in feature_nodes(name, feature)
        if linked.intersection(node["depends_on"])
    }
    other_parts = any(
        key != wall["part"] and f"feature.{row['body']}" in linked
        for key, row in graph["parts"].items()
    )
    if other_parts or uses != {f"feature.{cut}"} or cut_feature["stock"] == request.opening:
        raise ValueError("The linked opening or wall definition is shared by other geometry")

    start_x, start_y = edit["from_mm"]
    end_x, end_y = edit["to_mm"]
    if (start_x, start_y) == (end_x, end_y):
        raise ValueError("The connector must move to a new board position")
    pose = mapping.board_pose.location()
    a, b = (
        Vertex.makeVertex(*point).moved(pose).Center()
        for point in (
            (0, 0, 0),
            (end_x - start_x, start_y - end_y, 0),
        )
    )
    delta = (b - a).toTuple()
    wall_rotation = plan["placements"][request.wall].get("rotation", IDENTITY)
    frame = plan["frame_poses"].get(bracket.get("frame"), {})
    return [
        {
            "op": "feature.replace",
            "id": request.opening,
            "value": opening | {"origin": translated(opening["origin"], delta, wall_rotation)},
        },
        {
            "op": "occurrence.place",
            "id": request.bracket,
            "origin_mm": translated(bracket["origin"], delta, frame.get("rotation", IDENTITY)),
        },
    ]


def copy_members(root, bundle, names):
    origin, manifest, _, fingerprint = verified_manifest(bundle["handle"])
    for name in names:
        if name in manifest["sha256"]:
            copy_checked(origin, manifest, name, root / name)
    return fingerprint


def electromechanical_plan(request: ElectromechanicalPlan, *, brief=None, chat_review=False):
    pin = Read(project=request.project, branch=request.branch, revision=request.base)
    parent = load(pin)
    base_cad = native_pin(pin, parent)
    source, index, _, original_hash = verified_manifest(request.fit)
    if index["status"] != "ecad_review":
        raise ValueError("Select a signed board fit on the same native base revision")
    baseline = json.loads(signed_bytes(source, index, "ecad-fit.json"))
    if baseline["mechanical"] != base_cad.pin or baseline["status"] != "clear":
        raise ValueError(
            "The signed board fit must be clear on this exact project, branch and base"
        )
    metadata = parent.get("metadata", {})
    parent_board = metadata.get("electronics", {}).get("board_sha256")
    if parent_board and parent_board != index["eda"]["board_sha256"]:
        raise ValueError(
            "The starting PCB differs from the board recorded in the accepted revision"
        )

    moved = eda_plan(BoardMove(handle=request.fit, ref=request.connector.ref, at_mm=request.at_mm))
    placement = FitPlacement.model_validate(baseline["mapping"])
    operations = move_targets(parent, request, placement, moved["eda_change"])
    board = moved["eda"]
    settings = ProjectIntent.model_validate(
        metadata
        | {
            "electronics": {
                "board_sha256": board["board_sha256"],
                "schematic_sha256": board["schematic_sha256"],
                "connector": request.connector.ref,
                "inputs_sha256": digest(request.model_dump(exclude={"fit"})),
            }
        }
    )
    command = Write(
        project=request.project,
        branch=request.branch,
        base=request.base,
        key=request.key,
        operations=operations,
        metadata=settings,
    )
    record = trial_record(command)
    revision = digest(record)
    record["revision"] = revision
    mechanical = preview(command)
    if mechanical["revision"] != revision:
        raise Conflict(
            "PREVIEW_CHANGED: rebuild the electromechanical option from the current head"
        )
    candidate = native_pin(pin, record)
    old_wall = check_placed_board(moved["handle"], placement, base_cad)
    fit = check_placed_board(moved["handle"], placement, candidate)
    validation = eda_validate(
        ValidateBoard(
            handle=moved["handle"], expected=[request.connector], kicad=request.manufacturing
        )
    )
    harness = harness_plan(HarnessPlan(handle=fit["handle"], **request.harness.model_dump()))
    blocked = {
        "mechanical": not mechanical["can_commit"],
        "board_fit": fit["ecad"]["status"] != "clear",
        "electrical": bool(validation["validation"]["issues"])
        or request.manufacturing
        and validation["validation"]["kicad"]["status"] != "checked",
        "harness": harness["harness"]["status"] != "clear",
    }
    ready = not any(blocked.values())
    simulation = (
        simulation_export(HarnessSimulation(handle=harness["handle"], **request.dc.model_dump()))
        if ready
        else None
    )
    export = (
        eda_export(ExportBoard(handle=moved["handle"], manufacturing=request.manufacturing))
        if ready
        else None
    )

    with workdir() as folder:
        root = Path(folder)
        primary = [
            "assembly.glb",
            "assembly.step",
            "harness-fit.json",
            "harness-review.json",
            "centerline.step",
            "harness.step",
            "harness-cuts.csv",
        ]
        route_files = {
            route[key]
            for route in harness["harness"]["candidates"]
            for key in ("step_file", "viewer_file")
            if key in route
        }
        sources = {
            "base_fit": original_hash,
            "board": copy_members(
                root,
                moved,
                [
                    "board.kicad_pcb",
                    "board.kicad_sch",
                    "board.step",
                    "eda-change.json",
                    "eda-design.json",
                ],
            ),
            "mechanical": copy_members(
                root,
                mechanical,
                [
                    "command.json",
                    "plan.json",
                    "source.json",
                    "properties.json",
                    *(["materials.json"] if "materials.json" in mechanical["sha256"] else []),
                    *(
                        name
                        for name in mechanical["sha256"]
                        if name.startswith("part-") and name.endswith(".step")
                    ),
                ],
            ),
            "fit": copy_members(root, fit, ["ecad-fit.json", "mechanical.step"]),
            "validation": copy_members(
                root, validation, ["eda-validation.json", "kicad-drc.json", "kicad-erc.json"]
            ),
            "harness": copy_members(root, harness, sorted(set(primary) | route_files)),
        }
        case_source, case_index, _, sources["old_wall_fit"] = verified_manifest(old_wall["handle"])
        for name in ("assembly.step", "assembly.glb", "ecad-fit.json"):
            copy_checked(case_source, case_index, name, root / ("old-wall-" + name))
        if simulation is not None and export is not None:
            sources["simulation"] = copy_members(
                root, simulation, ["harness.cir", "harness-dc.json", "ngspice.txt"]
            )
            sources["fabrication"] = copy_members(
                root,
                export,
                [
                    "pcb-placements.csv",
                    "pcb-netlist.csv",
                    "pcb-bom.csv",
                    "eda-export.json",
                    *export["export"]["fabrication_files"],
                ],
            )
        receipt = {
            "base": request.base,
            "candidate": candidate.pin,
            "board": board,
            "move": moved["eda_change"],
            "operations": operations,
            "old_wall_fit": old_wall["ecad"],
            "fit": fit["ecad"],
            "validation": validation["validation"],
            "harness": harness["harness"],
            "simulation": simulation["simulation"] if simulation is not None else None,
            "manufacturing_files": export["export"]["fabrication_files"]
            if export is not None
            else [],
            "blockers": [key for key, present in blocked.items() if present],
            "sources": sources,
        }
        save(root, "electromechanical.json", receipt)
        verification = (
            review(root, *brief, step_name="mechanical.step") if brief is not None else None
        )
        return publish_files(
            root,
            {
                "status": "electromechanical_preview",
                "project": request.project,
                "branch": request.branch,
                "revision": revision,
                "base": request.base,
                "can_commit": ready
                and (verification is None or verification["status"] == "passed"),
                **({"brief_checks": verification} if verification is not None else {}),
                **(
                    {"review_mode": "brief" if brief is not None else "geometry"}
                    if chat_review
                    else {}
                ),
                "mass_g": mechanical["mass_g"],
                "issues": mechanical["issues"] + [{"code": name} for name in receipt["blockers"]],
                "source": board["board_sha256"],
                "solids": harness["solids"],
                "harness": harness["harness"],
                "electromechanical": receipt,
            },
        )


def electromechanical_commit(request: BundleRef):
    root, manifest, _, fingerprint = verified_manifest(request.handle)
    if manifest.get("status") != "electromechanical_preview" or not manifest["can_commit"]:
        raise Conflict("ELECTROMECHANICAL_BLOCKED: select a passing synchronized preview")
    verify_files(root, manifest)
    command = Write.model_validate_json(signed_bytes(root, manifest, "command.json"))
    accepted = commit(command, reviewed_revision=manifest["revision"])
    return {
        "project": command.project,
        "branch": command.branch,
        "revision": accepted["revision"],
        "board_sha256": accepted["metadata"]["electronics"]["board_sha256"],
        "package_manifest_sha256": fingerprint,
    }
