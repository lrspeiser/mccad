"""Revision-pinned setup, offline milling simulation and signed LinuxCNC release."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import Field, TypeAdapter

from .api import outputs, worker
from .cad_evidence import pin_cad
from .cam_inputs import POST, CamSetup, PostCAM, SimulateCAM
from .cam_path import program_moves
from .delivery import copy_checked, signed_bytes, verify_files
from .packages import publish_files, save, verified_manifest
from .project_intent import Name
from .release import PUBLIC_KEY, approval_message
from .revisions import Project
from .study import digest
from .validation import Strict

SETUP_FILES = ("cam-setup.json", "cam-geometry.json", "cam-target.step")
SIMULATION_FILES = ("cam-path.json", "cam-simulation.json", "cam-remaining.step", "assembly.glb")


class CamReviewer(Strict):
    public_key: PUBLIC_KEY
    projects: list[Project] = Field(min_length=1, max_length=100)
    machines: list[Project] = Field(min_length=1, max_length=100)


def formatted(value):
    return f"{value:.6f}".rstrip("0").rstrip(".") if value else "0"


def linuxcnc_program(setup, moves):
    tool = setup.tool
    lines = [
        f"(Outpace {POST} machine {setup.machine.id})",
        "(Run full program from its reviewed start position)",
        "G21 G90 G17 G94 G40 G80 G54 G61.1 G97",
        "M5 M9",
    ]
    next_label = 100

    def guard(expression, reason):
        nonlocal next_label
        lines.extend(
            [f"o{next_label} if [{expression}]", f"  (ABORT, {reason})", f"o{next_label} endif"]
        )
        next_label += 1

    def must_match(parameter, value, reason):
        guard(f"ABS[#{parameter} - {formatted(value)}] GT 0.001", reason)

    guard(f"#5400 NE {tool.number}", "Loaded tool differs from reviewed setup")
    guard("#5210 NE 0", "Clear the local coordinate offset before running")
    must_match("5230", 0, "G54 rotation differs from reviewed setup")
    for i, coordinate in enumerate(setup.machine.g54_machine_mm):
        must_match(str(5221 + i), coordinate, "G54 origin differs from reviewed setup")
    must_match("5410", tool.diameter_mm, "Tool table diameter differs from reviewed setup")
    lines.append(f"G43 H{tool.number}")
    for parameter, length in (("5081", 0), ("5082", 0), ("5083", tool.tool_table_z_mm)):
        must_match(parameter, length, "Tool offset differs from reviewed setup")
    for i, coordinate in enumerate(setup.start_mm):
        must_match(str(5420 + i), coordinate, "Move to the reviewed start position before running")
    lines.extend([f"S{setup.spindle_rpm} M3", f"G4 P{setup.spinup_seconds}"])
    for move in moves:
        words = " ".join(
            axis + formatted(end)
            for axis, start, end in zip("XYZ", move["from_mm"], move["to_mm"], strict=True)
            if start != end
        )
        mode = move["mode"]
        if mode == "rapid":
            lines.append(f"G0 {words}")
        else:
            feed = setup.plunge_mm_min if mode == "plunge" else setup.feed_mm_min
            lines.append(f"G1 {words} F{feed}")
    lines.extend(["M5 M9", "M30"])
    return ("\n".join(lines) + "\n").encode("ascii")


def setup_plan(request: CamSetup):
    cap = pin_cad(request.source)
    if request.part not in cap.parts:
        raise ValueError("The selected solid is outside this CAD configuration")
    moves = program_moves(request)
    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, exist_ok=True, parents=True)
    with TemporaryDirectory(dir=directory) as temp:
        root = Path(temp)
        save(root, "cam-setup.json", request.model_dump(mode="json"))
        source = root / "source"
        source.mkdir()
        try:
            cap.stage(source, viewer=False)
            worker("cam_geometry", root, "prepare", timeout_s=120)
        finally:
            from shutil import rmtree

            rmtree(source)
        geometry = json.loads((root / "cam-geometry.json").read_text())
        return publish_files(
            root,
            {
                "status": "cam_setup",
                "project": request.project,
                "source": cap.pin,
                "machine": request.machine.id,
                "postprocessor": POST,
                "part": request.part,
                "moves": len(moves),
                "target": geometry,
            },
        )


def simulate_cam(request: SimulateCAM):
    origin, index, _, fingerprint = verified_manifest(request.setup)
    if index["status"] != "cam_setup":
        raise ValueError("Select a signed CAM setup")
    setup = CamSetup.model_validate_json(signed_bytes(origin, index, "cam-setup.json"))
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        for name in SETUP_FILES:
            copy_checked(origin, index, name, root / name)
        worker("cam_geometry", root, "simulate", timeout_s=300)
        report = json.loads((root / "cam-simulation.json").read_text())
        path = json.loads((root / "cam-path.json").read_text())
        if path["moves"] != program_moves(setup):
            raise ValueError("Simulated path differs from the reviewed setup")
        context = {
            **{
                key: index[key] for key in ("project", "source", "machine", "postprocessor", "part")
            },
            "setup_manifest_sha256": fingerprint,
        }
        evidence = None
        if report["status"] == "passed":
            evidence = {
                "version": "mccad.cam-approval.v1",
                **context,
                "path_sha256": digest(path["moves"]),
                "simulation_report_sha256": digest(report),
                "program_sha256": hashlib.sha256(
                    linuxcnc_program(setup, path["moves"])
                ).hexdigest(),
            }
            save(root, "cam-approval-challenge.json", evidence)
        return publish_files(
            root,
            {"status": "cam_simulation", **context, "report": report, "challenge": evidence},
        )


def cam_post(request: PostCAM):
    origin, index, _, fingerprint = verified_manifest(request.simulation)
    if index["status"] != "cam_simulation" or index.get("challenge") is None:
        raise ValueError("A passing signed CAM simulation is required")
    verify_files(origin, index)
    challenge = json.loads(signed_bytes(origin, index, "cam-approval-challenge.json"))
    report = json.loads(signed_bytes(origin, index, "cam-simulation.json"))
    path = json.loads(signed_bytes(origin, index, "cam-path.json"))
    setup = CamSetup.model_validate_json(signed_bytes(origin, index, "cam-setup.json"))
    if (
        challenge != index["challenge"]
        or report["status"] != "passed"
        or challenge["simulation_report_sha256"] != digest(report)
        or challenge["path_sha256"] != digest(path["moves"])
        or challenge["postprocessor"] != POST
        or setup.machine.id != challenge["machine"]
        or setup.project != challenge["project"]
        or path["moves"] != program_moves(setup)
    ):
        raise ValueError("CAM simulation and authority do not match")
    config = outputs() / "cam-reviewers.json"
    if not config.is_file():
        raise ValueError("No CAM reviewers are configured for this workspace")
    reviewers = TypeAdapter(dict[Name, CamReviewer]).validate_json(config.read_bytes())
    reviewer = reviewers.get(request.reviewer)
    if (
        not reviewer
        or setup.project not in reviewer.projects
        or setup.machine.id not in reviewer.machines
    ):
        raise ValueError("Reviewer is outside the project or machine approval scope")
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(reviewer.public_key)).verify(
            bytes.fromhex(request.signature), approval_message(challenge, request.reviewer, [])
        )
    except InvalidSignature as exc:
        raise ValueError("Reviewer signature does not match the simulated program") from exc
    program = linuxcnc_program(setup, path["moves"])
    if hashlib.sha256(program).hexdigest() != challenge["program_sha256"]:
        raise ValueError("Postprocessor output differs from the approved program")
    receipt = {
        "challenge": challenge,
        "simulation_manifest_sha256": fingerprint,
        "reviewer": request.reviewer,
        "public_key": reviewer.public_key,
        "signature": request.signature,
    }
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        for name in SETUP_FILES + SIMULATION_FILES + ("cam-approval-challenge.json",):
            if name in index["sha256"]:
                copy_checked(origin, index, name, root / name)
        (root / "program.ngc").write_bytes(program)
        save(root, "cam-approval.json", receipt)
        return publish_files(
            root,
            {
                "status": "cam_posted",
                "project": setup.project,
                "reviewer": request.reviewer,
                "machine": setup.machine.id,
                "postprocessor": POST,
                "program_sha256": challenge["program_sha256"],
                "source": challenge["source"],
            },
            run=digest(receipt)[:32],
        )
