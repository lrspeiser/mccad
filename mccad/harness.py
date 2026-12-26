"""Plan a revision-bound point-to-point harness and export its passive DC model."""

import csv
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Annotated

from pydantic import Field, model_validator

from .api import worker
from .assembly_edit import Vector
from .bom import spreadsheet_text
from .delivery import BundleRef, copy_checked, signed_bytes
from .eda import Ref, workdir
from .packages import publish_files, save, verified_manifest
from .revisions import FeatureID
from .validation import Strict

Span = Annotated[float, Field(gt=0, le=2500)]
Pin = Annotated[str, Field(min_length=1, max_length=32, pattern=r"^[0-9A-Za-z_.+-]+$")]
Net = Annotated[str, Field(min_length=1, max_length=120)]
Description = Annotated[str, Field(min_length=1, max_length=160)]


class Wire(Strict):
    id: FeatureID
    source_pin: Pin
    remote_pin: Pin
    awg: int = Field(ge=8, le=40)
    color: Description
    insulated_od_mm: Span
    strip_mm: float = Field(ge=0, le=25)
    service_allowance_mm: float = Field(default=0, ge=0, le=500)
    contact_ohm_each_end: float = Field(default=0, ge=0, le=10)

    @model_validator(mode="after")
    def insulated_size(self):
        if self.insulated_od_mm < gauge_diameter(self.awg):
            raise ValueError("Insulated wire diameter is below the nominal copper gauge diameter")
        return self


class Remote(Strict):
    name: Description
    at_mm: Vector
    entry_direction: Vector
    pins: dict[Pin, Net] = Field(min_length=1, max_length=64)
    termination: Description

    @model_validator(mode="after")
    def direction(self):
        if abs(math.hypot(*self.entry_direction) - 1) > 1e-6:
            raise ValueError("Use a unit cable direction for the remote termination")
        return self


class Plug(Strict):
    length_mm: Span
    diameter_mm: Span
    service_travel_mm: Span
    termination: Description
    basis: Description


class Route(Strict):
    id: FeatureID
    via_mm: list[Vector] = Field(default_factory=list, max_length=16)
    bend_radius_mm: Span


class HarnessDesign(Strict):
    footprint: Ref
    plug: Plug
    remote: Remote
    wires: list[Wire] = Field(min_length=1, max_length=64)
    bundle_od_mm: Span
    minimum_bend_radius_mm: Span
    clearance_mm: float = Field(default=0.5, ge=0, le=30)
    routes: list[Route] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def layout_constraints(self):
        for key in ("id", "source_pin", "remote_pin"):
            if len({getattr(wire, key) for wire in self.wires}) != len(self.wires):
                raise ValueError("Assign each wire ID and connector pin once")
        if len({route.id for route in self.routes}) != len(self.routes):
            raise ValueError("Give each routing option a distinct ID")
        if (
            self.bundle_od_mm > self.plug.diameter_mm
            or sum(w.insulated_od_mm**2 for w in self.wires) > self.bundle_od_mm**2 + 1e-8
        ):
            raise ValueError(
                "The declared cable bundle cannot contain the wires and fit through the plug"
            )
        for route in self.routes:
            if route.bend_radius_mm <= self.bundle_od_mm / 2:
                raise ValueError("A swept bend radius must exceed the cable radius")
        if any(
            abs(value) > 12000
            for point in [self.remote.at_mm, *(pt for r in self.routes for pt in r.via_mm)]
            for value in point
        ):
            raise ValueError("Cable waypoints must be within the supported CAD world coordinates")
        return self


class HarnessPlan(HarnessDesign, BundleRef):
    pass


class DCModel(Strict):
    supply_wire: FeatureID
    return_wire: FeatureID
    source_voltage_v: float = Field(gt=0, le=60)
    load_ohm: float = Field(gt=0, le=1e7)
    verify_ngspice: bool = False


class HarnessSimulation(DCModel, BundleRef):
    pass


def gauge_diameter(awg):
    return 0.127 * 92 ** ((36 - awg) / 39)


def pin_map(board, request):
    component = board["components"].get(request.footprint)
    if not component:
        raise ValueError("Select a footprint from the pinned board")
    wires, issues = [], []
    for wire in request.wires:
        nets = {pad["net"] for pad in component["pads"] if pad["pin"] == wire.source_pin}
        remote = request.remote.pins.get(wire.remote_pin)
        if remote is None or nets != {remote}:
            issues.append(
                {
                    "code": "pin_net_mismatch",
                    "wire": wire.id,
                    "source_pin": wire.source_pin,
                    "remote_pin": wire.remote_pin,
                    "expected_net": remote,
                    "board_nets": sorted(net for net in nets if net is not None),
                    "occurrences": ["pcb_" + request.footprint],
                }
            )
        wires.append(wire.model_dump() | {"net": remote})
    return wires, issues


def cut_table(root, wires):
    keys = (
        "id",
        "source_ref",
        "source_pin",
        "remote_ref",
        "remote_pin",
        "net",
        "awg",
        "color",
        "cut_mm",
        "strip_mm",
        "source_termination",
        "remote_termination",
        "resistance_ohm_20c",
    )
    with (root / "harness-cuts.csv").open("w", newline="", encoding="utf-8") as stream:
        table = csv.writer(stream)
        table.writerow(keys)
        for row in wires:
            table.writerow([spreadsheet_text(row[key]) for key in keys])


def harness_plan(request: HarnessPlan):
    source, manifest, _, manifest_sha = verified_manifest(request.handle)
    if manifest.get("status") != "ecad_review":
        raise ValueError("Use a signed board fit review for the harness")
    board = json.loads(signed_bytes(source, manifest, "eda-design.json"))
    fit = json.loads(signed_bytes(source, manifest, "ecad-fit.json"))
    parent = {
        "board_sha256": manifest["eda"]["board_sha256"],
        "fit_manifest_sha256": manifest_sha,
        "mechanical": fit["mechanical"],
    }
    wires, pin_issues = pin_map(board, request)
    with workdir() as temp:
        root = Path(temp)
        for name, dest in (
            ("assembly.step", "site.step"),
            ("eda-design.json", "upstream-board.json"),
            ("ecad-fit.json", "upstream-ecad-fit.json"),
            ("board.kicad_pcb", "board.kicad_pcb"),
        ):
            copy_checked(source, manifest, name, root / dest)
        save(
            root,
            "harness-input.json",
            {
                "request": request.model_dump(exclude={"handle"}),
                "pin_issues": pin_issues,
                "source": parent,
                "solids": manifest["solids"],
            },
        )
        worker("harness_geometry", root, timeout_s=180)
        report = json.loads((root / "harness-fit.json").read_text())
        if report.get("diagnostic"):
            raise ValueError(report["diagnostic"])
        length = report["centerline_length_mm"]
        if length is not None:
            for wire in wires:
                cut = length + wire["service_allowance_mm"] + 2 * wire["strip_mm"]
                area = math.pi * (gauge_diameter(wire["awg"]) / 2) ** 2
                wire.update(
                    {
                        "cut_mm": cut,
                        "area_mm2": area,
                        "resistance_ohm_20c": 0.017241 * (cut / 1000) / area
                        + 2 * wire["contact_ohm_each_end"],
                        "source_ref": request.footprint,
                        "remote_ref": request.remote.name,
                        "source_termination": request.plug.termination,
                        "remote_termination": request.remote.termination,
                    }
                )
        qualified_cuts = wires if report["status"] == "clear" else []
        if qualified_cuts:
            cut_table(root, qualified_cuts)
        result = {
            key: report[key] for key in ("status", "selected", "centerline_length_mm", "candidates")
        }
        save(
            root,
            "harness-review.json",
            {
                "result": result,
                "wires": qualified_cuts,
                "source": parent,
                "resistance_basis": "Nominal annealed copper at 20 C with declared contact resistance",
            },
        )
        native = fit.get("mechanical") or {}
        return publish_files(
            root,
            {
                "status": "harness_review",
                "harness": result,
                "source": parent["board_sha256"],
                "solids": report["viewer"]["occurrences"],
                **{key: native[key] for key in ("project", "branch", "revision") if key in native},
            },
        )


def verify_deck(root, voltage, current):
    program = shutil.which(os.getenv("MCCAD_NGSPICE", "ngspice"))
    if not program:
        raise ValueError("Install ngspice to verify this generated DC circuit")
    try:
        result = subprocess.run(
            [program, "-n", "-b", "harness.cir"],
            cwd=root,
            capture_output=True,
            check=True,
            text=True,
            timeout=20,
            env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("ngspice could not solve the generated harness circuit") from error
    rows = [line.split() for line in result.stdout.splitlines() if re.match(r"^\s*1\s+", line)]
    row = next((line for line in rows if len(line) == 5), None)
    if row is None:
        raise ValueError("Missing ngspice DC result row")
    _, _, positive, negative, supply_i = row
    actual_v, actual_i = float(positive) - float(negative), -float(supply_i)
    if not (
        math.isclose(actual_v, voltage, rel_tol=2e-6, abs_tol=1e-8)
        and math.isclose(actual_i, current, rel_tol=2e-6, abs_tol=1e-10)
    ):
        raise ValueError("ngspice DC results disagree with the independent resistance calculation")
    (root / "ngspice.txt").write_text(result.stdout)
    return {"load_voltage_v": actual_v, "current_a": actual_i}


def dc_deck(source_voltage_v, drive, returning, load_ohm):
    return (
        f"Outpace routed harness passive DC at 20 C\nVsrc input 0 {source_voltage_v:.14g}\n"
        f"Rdrive input remote_pos {drive:.14g}\nRreturn remote_return 0 {returning:.14g}\n"
        f"Rload remote_pos remote_return {load_ohm:.14g}\n.temp 20\n"
        f".dc Vsrc 0 {source_voltage_v:.14g} {source_voltage_v:.14g}\n"
        ".print dc v(remote_pos) v(remote_return) i(vsrc)\n.end\n"
    )


def simulation_export(request: HarnessSimulation):
    source, manifest, _, digest = verified_manifest(request.handle)
    if manifest.get("status") != "harness_review":
        raise ValueError("Select a checked harness bundle")
    review = json.loads(signed_bytes(source, manifest, "harness-review.json"))
    if review["result"]["status"] != "clear":
        raise ValueError("Resolve pinout and fit issues before exporting a harness circuit")
    wires = {wire["id"]: wire for wire in review["wires"]}
    if request.supply_wire not in wires or request.return_wire not in wires:
        raise ValueError("Supply and return must name wires in the checked cut list")
    supply, returning = wires[request.supply_wire], wires[request.return_wire]
    if supply["net"] == returning["net"]:
        raise ValueError("A passive DC loop requires distinct supply and return nets")
    drive, ret = supply["resistance_ohm_20c"], returning["resistance_ohm_20c"]
    current = request.source_voltage_v / (request.load_ohm + drive + ret)
    voltage = current * request.load_ohm
    with workdir() as temp:
        root = Path(temp)
        for name in (
            "board.kicad_pcb",
            "centerline.step",
            "harness.step",
            "harness-fit.json",
            "harness-cuts.csv",
            "harness-review.json",
        ):
            copy_checked(source, manifest, name, root / name)
        (root / "harness.cir").write_text(
            dc_deck(request.source_voltage_v, drive, ret, request.load_ohm)
        )
        verified = verify_deck(root, voltage, current) if request.verify_ngspice else None
        result = {
            "source": review["source"],
            "harness_manifest_sha256": digest,
            "scope": "Passive two-wire DC loop at 20 C with a declared resistive load",
            "source_voltage_v": request.source_voltage_v,
            "load_ohm": request.load_ohm,
            "supply": supply,
            "return": returning,
            "load_voltage_v": voltage,
            "current_a": current,
            "wire_drop_v": current * (drive + ret),
            "ngspice": verified,
        }
        save(root, "harness-dc.json", result)
        return publish_files(root, {"status": "harness_dc", "simulation": result})
