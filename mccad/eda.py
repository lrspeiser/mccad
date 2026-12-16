"""Signed KiCad revisions, PCB fit checks and optional independent KiCad validation."""

import csv
import json
import os
import re
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Handle, Instance, Pose, Vector
from .cad_evidence import CADSource, pin_cad
from .cad_ingest import UploadSource, upload_path
from .delivery import BundleRef, copy_checked, signed_bytes
from .kicad_board import connectivity, model, move_footprint, parse
from .packages import publish_files, save, sha, verified_manifest
from .revisions import Missing
from .validation import Strict

XY = Annotated[
    list[Annotated[float, Field(ge=-10000, le=10000)]], Field(min_length=2, max_length=2)
]
Ref = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.+-]{1,48}$")]
Span = Annotated[float, Field(gt=0, le=500)]


class BoardFile(UploadSource):
    format: Literal["kicad_pcb"] = "kicad_pcb"


class SchematicFile(UploadSource):
    format: Literal["kicad_sch"] = "kicad_sch"


class ImportBoard(Strict):
    board: BoardFile
    schematic: SchematicFile | None = None


class BoardMove(Strict):
    handle: Handle
    ref: Ref
    at_mm: XY


class Pinout(Strict):
    ref: Ref
    pins: dict[str, str | None] = Field(min_length=1, max_length=128)
    side: Literal["front", "back"] | None = None


class ValidateBoard(BundleRef):
    expected: list[Pinout] = Field(default_factory=list, max_length=64)
    kicad: bool = False


class Access(Strict):
    direction: Literal["+x", "-x", "+y", "-y"]
    travel_mm: Span
    clearance_mm: float = Field(default=0, ge=0, le=25)


class Envelope(Strict):
    ref: Ref
    size_mm: Annotated[list[Span], Field(min_length=3, max_length=3)]
    offset_mm: Vector = Field(default_factory=lambda: [0, 0, 0])
    basis: str = Field(min_length=3, max_length=200)
    access: Access | None = None


class Mount(Strict):
    hole: Ref
    occurrence: Instance
    min_radial_gap_mm: float = Field(default=0, ge=0, le=5)


class FitPlacement(Strict):
    board_pose: Pose = Field(default_factory=Pose)
    board_datum_mm: XY = Field(default_factory=lambda: [0, 0])
    envelopes: list[Envelope] = Field(default_factory=list, max_length=64)
    mounts: list[Mount] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def checks_are_distinct(self):
        if len({row.ref for row in self.envelopes}) != len(self.envelopes):
            raise ValueError("Declare each footprint envelope once")
        if len({row.hole for row in self.mounts}) != len(self.mounts):
            raise ValueError("Bind each selected drill to one mechanical pin")
        return self


class CheckFit(FitPlacement, BundleRef):
    mechanical: CADSource


class ExportBoard(BundleRef):
    manufacturing: bool = False
    layers: list[
        Literal[
            "F.Cu",
            "B.Cu",
            "F.Mask",
            "B.Mask",
            "F.Paste",
            "B.Paste",
            "F.Silkscreen",
            "B.Silkscreen",
            "Edge.Cuts",
        ]
    ] = Field(
        default_factory=lambda: ["F.Cu", "B.Cu", "F.Mask", "B.Mask", "Edge.Cuts"],
        min_length=1,
        max_length=9,
    )


def input_bytes(source):
    path = upload_path(source) / f"source.{source.format}"
    if not path.is_file():
        raise Missing("Complete the signed workspace upload before importing KiCad")
    data = path.read_bytes()
    if len(data) != source.size or sha256(data).hexdigest() != source.sha256:
        raise ValueError("Registered KiCad upload changed")
    return data


def workdir():
    root = outputs() / "v2"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return TemporaryDirectory(dir=root)


def board_model(root):
    return model(parse((root / "board.kicad_pcb").read_text(), "kicad_pcb"))


def signed_board(handle):
    root, manifest, _, digest = verified_manifest(handle)
    if manifest.get("status") not in {"eda_board", "eda_plan", "eda_export", "ecad_review"}:
        raise ValueError("Select a signed KiCad board revision")
    return root, manifest, digest


def stage_board(root, source, manifest):
    for name in ("board.kicad_pcb", "board.kicad_sch"):
        if name in manifest["sha256"]:
            copy_checked(source, manifest, name, root / name)


def summarize(board, root):
    return {
        "board_sha256": sha(root / "board.kicad_pcb"),
        "schematic_sha256": sha(root / "board.kicad_sch")
        if (root / "board.kicad_sch").exists()
        else None,
        "footprints": len(board["components"]),
        "nets": len(board["nets"]),
        "drills": len(board["drills"]),
        "segments": len(board["segments"]),
    }


def fit_build(root, board, options=None, source=None):
    defaults = {
        "board_pose": Pose().model_dump(),
        "board_datum_mm": [0, 0],
        "envelopes": [],
        "mounts": [],
    }
    save(
        root,
        "ecad-input.json",
        {"board": board, "options": options or defaults, "mechanical": source},
    )
    worker("pcb_geometry", root)
    result = json.loads((root / "ecad-fit.json").read_text())
    if result.get("diagnostic"):
        raise ValueError(result["diagnostic"])
    return result


def write_model(root, board):
    save(root, "eda-design.json", board)
    return summarize(board, root)


def import_bytes(pcb, schematic=None):
    with workdir() as temp:
        root = Path(temp)
        (root / "board.kicad_pcb").write_bytes(pcb)
        if schematic is not None:
            parse(schematic.decode("utf-8"), "kicad_sch")
            (root / "board.kicad_sch").write_bytes(schematic)
        board = board_model(root)
        design = write_model(root, board)
        fit_build(root, board)
        return publish_files(
            root,
            {"status": "eda_board", "eda": design, "source": design["board_sha256"], "solids": 1},
        )


def eda_import(request: ImportBoard):
    return import_bytes(
        input_bytes(request.board), input_bytes(request.schematic) if request.schematic else None
    )


def eda_design_read(request: BundleRef):
    source, manifest, _ = signed_board(request.handle)
    data = signed_bytes(source, manifest, "eda-design.json")
    return {"run": manifest["run"], "eda": manifest["eda"], "design": json.loads(data)}


def eda_plan(request: BoardMove):
    source, manifest, digest = signed_board(request.handle)
    text = signed_bytes(source, manifest, "board.kicad_pcb").decode("utf-8")
    original = parse(text, "kicad_pcb")
    before = model(original)
    updated, endpoints = move_footprint(text, original, before, request.ref, request.at_mm)
    after = model(parse(updated, "kicad_pcb"))
    if connectivity(before) != connectivity(after):
        raise ValueError("Placement change altered pin or net identity")
    with workdir() as temp:
        root = Path(temp)
        (root / "board.kicad_pcb").write_text(updated)
        if "board.kicad_sch" in manifest["sha256"]:
            copy_checked(source, manifest, "board.kicad_sch", root / "board.kicad_sch")
        design = write_model(root, after)
        fit_build(root, after)
        edit = {
            "ref": request.ref,
            "from_mm": before["components"][request.ref]["at_mm"],
            "to_mm": request.at_mm,
            "reanchored_endpoints": endpoints,
            "pin_net_identity_preserved": True,
            "base_board_sha256": manifest["eda"]["board_sha256"],
            "base_manifest_sha256": digest,
        }
        save(root, "eda-change.json", edit)
        return publish_files(
            root,
            {
                "status": "eda_plan",
                "eda": design,
                "eda_change": edit,
                "source": design["board_sha256"],
                "solids": 1,
            },
        )


def cli_path():
    configured = os.getenv("MCCAD_KICAD_CLI")
    if configured:
        return shutil.which(configured)
    local = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
    return shutil.which("kicad-cli") or shutil.which(local)


def run_cli(executable, root, arguments):
    with TemporaryDirectory() as configuration:
        result = subprocess.run(
            [executable, *arguments],
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            timeout=90,
            env={
                "PATH": os.environ.get("PATH", os.defpath),
                "LC_ALL": "C",
                "KICAD_CONFIG_HOME": configuration,
                "HOME": configuration,
            },
        )
    return result


def check_kicad(root, *, wanted):
    if not wanted:
        return {"status": "not_requested"}
    exe = cli_path()
    if not exe:
        return {"status": "unavailable"}
    version = run_cli(exe, root, ["version"])
    if version.returncode:
        raise RuntimeError("KiCad CLI could not report its version")
    command = [
        "pcb",
        "drc",
        "--format",
        "json",
        "--severity-error",
        "--exit-code-violations",
        "--output",
        "kicad-drc.json",
    ]
    checks = {}
    schematic = root / "board.kicad_sch"
    flat = schematic.is_file() and not parse(schematic.read_text(), "kicad_sch").all("sheet")
    checks["schematic"] = {
        "status": "hierarchy_unverified" if schematic.exists() else "not_supplied"
    }
    if flat:
        command.append("--schematic-parity")
        erc = run_cli(
            exe,
            root,
            [
                "sch",
                "erc",
                "--format",
                "json",
                "--severity-error",
                "--exit-code-violations",
                "--output",
                "kicad-erc.json",
                "board.kicad_sch",
            ],
        )
        if erc.returncode not in (0, 5) or not (root / "kicad-erc.json").is_file():
            raise ValueError("KiCad could not validate the supplied schematic")
        checks["schematic"] = {
            "status": "clean" if erc.returncode == 0 else "issues",
            "report": "kicad-erc.json",
        }
    drc = run_cli(exe, root, [*command, "board.kicad_pcb"])
    if drc.returncode not in (0, 5) or not (root / "kicad-drc.json").is_file():
        raise ValueError(f"KiCad could not validate the supplied PCB: {drc.stderr.strip()[-350:]}")
    checks["board"] = {
        "status": "clean" if drc.returncode == 0 else "issues",
        "report": "kicad-drc.json",
    }
    return {
        "status": "issues"
        if drc.returncode == 5 or checks["schematic"]["status"] == "issues"
        else "checked",
        "version": version.stdout.strip(),
        "checks": checks,
    }


def validate_pins(board, expected):
    issues = []
    for spec in expected:
        row = board["components"].get(spec.ref)
        if not row:
            issues.append({"code": "footprint_missing", "ref": spec.ref})
            continue
        side = "front" if row["layer"] == "F.Cu" else "back"
        if spec.side and spec.side != side:
            issues.append(
                {
                    "code": "footprint_side_mismatch",
                    "ref": spec.ref,
                    "expected": spec.side,
                    "actual": side,
                }
            )
        for number, net in spec.pins.items():
            actual = sorted({pad["net"] or "" for pad in row["pads"] if pad["pin"] == number})
            if actual != [net or ""]:
                issues.append(
                    {
                        "code": "pin_net_mismatch",
                        "ref": spec.ref,
                        "pin": number,
                        "expected": net,
                        "actual": actual,
                    }
                )
    return issues


def eda_validate(request: ValidateBoard):
    source, manifest, digest = signed_board(request.handle)
    with workdir() as temp:
        root = Path(temp)
        stage_board(root, source, manifest)
        board = board_model(root)
        issues = validate_pins(board, request.expected)
        checked = check_kicad(root, wanted=request.kicad)
        result = {
            "state": "issues" if issues or checked["status"] == "issues" else "review",
            "board_sha256": manifest["eda"]["board_sha256"],
            "board_manifest_sha256": digest,
            "pinouts_checked": len(request.expected),
            "issues": issues,
            "kicad": checked,
        }
        save(root, "eda-validation.json", result)
        return publish_files(root, {"status": "eda_validation", "validation": result})


def mcad_ecad_check(request: CheckFit):
    return check_placed_board(request.handle, request, pin_cad(request.mechanical))


def check_placed_board(handle, options, cad):
    source, manifest, _ = signed_board(handle)
    if len(cad.occurrences) > 256:
        raise ValueError("Choose a checked mechanical subassembly with at most 256 occurrences")
    with workdir() as temp:
        root = Path(temp)
        cad.stage(root, viewer=False)
        stage_board(root, source, manifest)
        board = board_model(root)
        design = write_model(root, board)
        placement = options.model_dump(exclude={"handle", "mechanical"})
        fit = fit_build(root, board, placement, cad.pin)
        result = {
            "status": fit["status"],
            "issue_count": len(fit["issues"]),
            "issues": fit["issues"],
            "mount_checks": len(fit["mounting"]),
            "envelopes_checked": len(fit["checked_envelopes"]),
        }
        return publish_files(
            root,
            {
                "status": "ecad_review",
                "eda": design,
                "ecad": result,
                "source": design["board_sha256"],
                "solids": fit["viewer"]["occurrences"],
                **{
                    key: cad.pin[key] for key in ("project", "branch", "revision") if key in cad.pin
                },
            },
        )


def write_tables(root, board):
    with (root / "pcb-placements.csv").open("w", newline="") as stream:
        out = csv.writer(stream)
        out.writerow(["ref", "layer", "x_mm_kicad", "y_mm_kicad", "angle_deg"])
        for ref, row in sorted(board["components"].items()):
            out.writerow([ref, row["layer"], *row["at_mm"], row["angle_deg"]])
    with (root / "pcb-netlist.csv").open("w", newline="") as stream:
        out = csv.writer(stream)
        out.writerow(["ref", "pin", "net"])
        for ref, pins in sorted(connectivity(board).items()):
            for pin, net in pins:
                if re.match(r"^\s*[=+\-@]", net):
                    net = "'" + net
                out.writerow([ref, pin, net])
    with (root / "pcb-bom.csv").open("w", newline="") as stream:
        from .bom import spreadsheet_text

        out = csv.writer(stream)
        out.writerow(["reference", "value", "footprint", "layer"])
        for ref, row in sorted(board["components"].items()):
            if row.get("exclude_from_bom"):
                continue
            out.writerow(
                [
                    spreadsheet_text(item)
                    for item in (ref, row["value"], row["library"], row["layer"])
                ]
            )


def emit_manufacturing(root, options):
    exe = cli_path()
    if not exe:
        raise ValueError("Install KiCad CLI to export Gerber and drill data")
    required = {"F.Cu", "B.Cu", "Edge.Cuts"}
    if not required <= set(options.layers):
        raise ValueError("Select both copper faces and Edge.Cuts for the two-layer export profile")
    layers = parse((root / "board.kicad_pcb").read_text(), "kicad_pcb").one("layers")
    if not layers or any(
        row.args and row.args[0].endswith(".Cu") and row.args[0] not in required
        for row in layers.children
    ):
        raise ValueError("Choose a two-layer PCB for Gerber export")
    for arguments in (
        [
            "pcb",
            "export",
            "gerbers",
            "--no-protel-ext",
            "--layers",
            ",".join(dict.fromkeys(options.layers)),
            "--output",
            "fab/",
            "board.kicad_pcb",
        ],
        ["pcb", "export", "drill", "--output", "fab/", "board.kicad_pcb"],
    ):
        result = run_cli(exe, root, arguments)
        if result.returncode:
            raise ValueError(f"KiCad fabrication export failed: {result.stderr.strip()[-350:]}")
    output = []
    for path in sorted((root / "fab").iterdir()):
        if not path.is_file():
            raise ValueError("Unexpected KiCad fabrication directory")
        name = "fab-" + path.name.lower()
        if not re.fullmatch(r"[a-z][a-z0-9_.-]{0,80}", name):
            raise ValueError("Unexpected KiCad fabrication filename")
        path.rename(root / name)
        output.append(name)
    (root / "fab").rmdir()
    if not any(name.endswith(".drl") for name in output) or not any(
        name.endswith(".gbr") for name in output
    ):
        raise ValueError("KiCad did not produce both Gerber and drill artifacts")
    return output


def eda_export(request: ExportBoard):
    source, manifest, _ = signed_board(request.handle)
    with workdir() as temp:
        root = Path(temp)
        stage_board(root, source, manifest)
        board = board_model(root)
        design = write_model(root, board)
        fit_build(root, board)
        write_tables(root, board)
        checked = check_kicad(root, wanted=request.manufacturing)
        files = emit_manufacturing(root, request) if request.manufacturing else []
        record = {"eda": design, "fabrication_files": files, "kicad": checked, "scope": "review"}
        if files:
            from .fab_readback import verify

            record["readback"] = verify(root, files, board)
            record["readback"]["release_authorized"] = False
            if "routing.json" in manifest["sha256"]:
                routing = json.loads(signed_bytes(source, manifest, "routing.json"))
                record["length_checks"] = routing["length_checks"]
            record["issues"] = (
                checked["status"] != "checked"
                or record["readback"]["status"] != "checked_subset"
                or any(not v["passed"] for v in record.get("length_checks", []))
            )

        save(root, "eda-export.json", record)
        return publish_files(
            root,
            {
                "status": "eda_export",
                "eda": design,
                "solids": 1,
                "source": design["board_sha256"],
                "export": record,
            },
        )
