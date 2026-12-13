"""Synthesize a manually operated, horizontal quarter-turn cover from a service opening."""

import csv
import json
from itertools import product
from math import pi, radians
from typing import Literal

from pydantic import Field, model_validator

from .api import worker
from .joints import NUT, NUT_MM, PITCH_MM, SCREWS, WASHER, add_hardware
from .motion import gap, swept_bounds
from .packages import save
from .requirements import Candidate, Check, Requirement
from .revisions import Custom
from .stock import SHEETS
from .travel import require_solver
from .validation import Strict

RIM = 32
LAP = 20
OFFSET = 12.5
PLAY = 0.3
SLEEVE_R = 3
PIVOT_R = 3.25
STEEL = 7900


class KeepOut(Strict):
    """Reserved XY column above the top of the mounting frame."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    x_mm: float = Field(ge=-1000, le=1000)
    y_mm: float = Field(ge=-1000, le=1000)
    width_mm: float = Field(gt=0.01, le=1000)
    depth_mm: float = Field(gt=0.01, le=1000)

    @property
    def box(self):
        return [self.x_mm, self.y_mm, self.x_mm + self.width_mm, self.y_mm + self.depth_mm]


class Access(Requirement):
    kind: Literal["clear_aperture.v1"]
    opening_width_mm: int = Field(ge=30, le=350)
    opening_depth_mm: int = Field(ge=30, le=350)
    material: Literal["clear_pc", "6061_t6"]
    min_sheet_mm: float = Field(gt=0, le=8)
    min_clearance_mm: float = Field(default=2, ge=0.1, le=20)
    duration_s: float = Field(default=1, ge=0.05, le=60)
    max_ideal_torque_nm: float | None = Field(default=None, gt=0.01, le=1000)
    keepouts: list[KeepOut] = Field(default_factory=list, max_length=12)
    objectives = ("mass_g", "swept_box_area_mm2", "tie_break_index")
    limitations = (
        "Manual planar motion about a fixed vertical pin. Assumes an ideal concentric bearing and flush frame mounts.",
        "Keepouts reserve columns above the frame. Clearance uses a conservative rectangular leaf footprint.",
        "No latch, seal, stops, host attachment, tool-access, wear, friction, load rating or tolerance qualification.",
        "Listed materials exclude sleeve fabrication, machining, host hardware, tax and shipping.",
    )

    @model_validator(mode="after")
    def unique(self):
        if len({k.name for k in self.keepouts}) != len(self.keepouts):
            raise ValueError("duplicate obstacle")
        return self

    @property
    def footprint(self):
        return [-LAP, -LAP, self.opening_width_mm + LAP, self.opening_depth_mm + LAP]

    @property
    def opening(self):
        return [0, 0, self.opening_width_mm, self.opening_depth_mm]

    def candidates(self):
        w, h = self.opening_width_mm, self.opening_depth_mm
        for sheet in SHEETS:
            if sheet.material != self.material:
                continue
            g = sheet.thickness_mm
            layout = sheet.nest(w + 2 * RIM, h + 2 * RIM, 2)
            # Three washers, two plates, sleeve end play, a nut and at least one pitch of tail.
            grip = 3 + 2 * g + PLAY + NUT_MM
            length = next((n for n in sorted(SCREWS) if n >= grip + PITCH_MM), max(SCREWS))
            area = (
                (w + 2 * RIM) * (h + 2 * RIM)
                - w * h
                - 5 * pi * 2.25**2
                + (w + 2 * LAP) * (h + 2 * LAP)
                - pi * (PIVOT_R**2 + 5**2)
            )
            mass = (
                area * g * sheet.density_kg_m3 * 1e-6
                + pi * (SLEEVE_R**2 - 2.15**2) * (g + PLAY) * STEEL * 1e-6
                + SCREWS[length].mass_g
                + NUT.mass_g
                + 3 * WASHER.mass_g
            )
            for i, (right, top, turn) in enumerate(
                product([False, True], [False, True], [90, -90])
            ):
                pivot = [w + OFFSET if right else -OFFSET, h + OFFSET if top else -OFFSET]
                bounds = swept_bounds(self.footprint, pivot, turn)
                footprint_area = round((bounds[2] - bounds[0]) * (bounds[3] - bounds[1]), 6)
                params = {
                    "sheet_sku": sheet.sku,
                    "gauge_mm": g,
                    "screw_mm": length,
                    "pivot_mm": pivot,
                    "travel_deg": turn,
                    "swept_bounds_mm": bounds,
                }
                checks = [
                    Check("min_sheet_mm", g, self.min_sheet_mm, True),
                    Check("stock_capacity", layout["per_sheet"], 1, True),
                    Check("screw_tail_mm", length - grip, PITCH_MM, True),
                    Check("mass_g", mass, self.max_mass_g),
                    Check(
                        "open_gap_mm",
                        round(gap(self.footprint, pivot, radians(turn), self.opening), 6),
                        self.min_clearance_mm,
                        True,
                    ),
                ]
                for obstacle in self.keepouts:
                    for label, angle in [("closed", 0), ("open", turn)]:
                        checks.append(
                            Check(
                                label + "." + obstacle.name,
                                gap(self.footprint, pivot, radians(angle), obstacle.box),
                                self.min_clearance_mm,
                                True,
                            )
                        )
                yield Candidate(params, checks, (mass, footprint_area, i))

    def source(self, trial):
        require_solver()
        return Custom(kind="custom.v1", graph=geometry(self, trial.parameters))

    def verify(self, root, trial, built):
        p = trial.parameters
        save(root, "motion-case.json", {"requirement": self.model_dump(), "design": p})
        worker("access_check", root)
        report = json.loads((root / "motion.json").read_text())
        blocked = {
            name: row for name, row in report["obstacles"].items() if row["status"] != "clear"
        }
        cost = issue_materials(root, self, p)
        built["motion"] = {
            "travel_deg": p["travel_deg"],
            "pivot_mm": p["pivot_mm"],
            "blocked": blocked,
            "dynamics": report["dynamics"],
            "access_gap_mm": report["access_gap_mm"],
            "listed_usd_cents": cost,
            "intervals": sum(len(r.get("intervals", [])) for r in report["obstacles"].values()),
        }
        checks = [
            Check("sweep_failures", len(blocked), 0),
            Check("pose_interferences", report["pose_interferences"], 0),
            Check("radial_clearance_mm", report["radial_clearance_mm"], 0.2, True),
            Check("end_play_mm", report["end_play_mm"], 0.25, True),
            Check("stock_mass_error_g", abs(built["mass_g"] - trial.score[0]), 1e-4),
            Check("access_gap_mm", report["access_gap_mm"], self.min_clearance_mm, True),
        ]

        if self.max_ideal_torque_nm is not None:
            checks.append(
                Check(
                    "ideal_torque_nm",
                    report["dynamics"]["ideal_peak_abs"],
                    self.max_ideal_torque_nm,
                )
            )
        return checks


def geometry(spec, p):
    w, h = spec.opening_width_mm, spec.opening_depth_mm
    g = p["gauge_mm"]
    x, y = p["pivot_mm"]
    rho = next(s.density_kg_m3 for s in SHEETS if s.sku == p["sheet_sku"])
    f, parts, occ = {}, {}, {}
    graph = {
        "version": "model.v1",
        "unit": "mm",
        "features": f,
        "parts": parts,
        "occurrences": occ,
        "frames": {"bearing": {"origin": [x, y, 0]}, "swing": {"origin": [x, y, 1]}},
    }

    def box(name, origin, size):
        f[name] = {"op": "box", "origin": origin, "size": size}

    def bore(name, stock, u, v, r):
        f[name + "_tool"] = {
            "op": "cylinder",
            "origin": [u, v, -1],
            "height": round(g + 2, 3),
            "radius": r,
        }
        f[name] = {"op": "cut", "stock": stock, "tool": name + "_tool"}
        return name

    box("blank", [-RIM, -RIM, 0], [w + 2 * RIM, h + 2 * RIM, g])
    box("window", [0, 0, -1], [w, h, round(g + 2, 3)])
    f["rim"] = {"op": "cut", "stock": "blank", "tool": "window"}
    last = bore("drilled", "rim", x, y, 2.25)
    for i, (u, v) in enumerate(product([-26, w + 26], [-26, h + 26])):
        last = bore(f"mount_{i}", last, u, v, 2.25)
    parts["frame"] = {"body": last, "density_kg_m3": rho}
    occ["frame"] = {"part": "frame", "origin": [0, 0, -g]}
    box("lid", [-LAP, -LAP, 0], [w + 2 * LAP, h + 2 * LAP, g])
    bore("pivot", "lid", x, y, PIVOT_R)
    bore("leaf", "pivot", w - x, h - y, 5)
    parts["leaf"] = {"body": "leaf", "density_kg_m3": rho}
    occ["leaf"] = {"part": "leaf", "origin": [-x, -y, 0], "frame": "swing"}
    f["tube"] = {
        "op": "cylinder",
        "origin": [0, 0, 0],
        "height": round(g + PLAY, 3),
        "radius": SLEEVE_R,
    }
    bore("sleeve", "tube", 0, 0, 2.15)
    parts["sleeve"] = {"body": "sleeve", "density_kg_m3": STEEL}
    add_hardware(graph, p["screw_mm"])
    for name, part, z in [
        ("thrust", "m4_washer", 0),
        ("sleeve", "sleeve", 1),
        ("retainer", "m4_washer", 1 + g + PLAY),
        ("bolt", "m4_screw", 2 + g + PLAY),
        ("lower", "m4_washer", -g - 1),
        ("nut", "m4_nut", -g - 1 - NUT_MM),
    ]:
        occ[name] = {"part": part, "origin": [0, 0, round(z, 3)], "frame": "bearing"}
    return graph


def issue_materials(root, spec, p):
    sheet = next(s for s in SHEETS if s.sku == p["sheet_sku"])
    w, h = spec.opening_width_mm, spec.opening_depth_mm
    nesting = sheet.nest(w + 2 * RIM, h + 2 * RIM, 2)
    rows = [
        sheet.record()
        | {"quantity": nesting["sheets"], "subtotal_usd_cents": nesting["subtotal_usd_cents"]},
        SCREWS[p["screw_mm"]].order(1),
        WASHER.order(3),
        NUT.order(1),
    ]
    save(
        root,
        "procurement.json",
        {"catalog": rows, "two_frame_size_blanks": nesting, "open_items": list(spec.limitations)},
    )
    with (root / "buy.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "vendor",
                "sku",
                "unit",
                "quantity",
                "price_usd_cents",
                "subtotal_usd_cents",
                "url",
                "observed",
                "status",
            ],
            extrasaction="ignore",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)
    with (root / "make.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["part", "quantity", "stock", "thickness_mm", "geometry", "note"])
        for name in ["frame", "leaf"]:
            writer.writerow(
                [
                    name,
                    1,
                    sheet.sku,
                    p["gauge_mm"],
                    name + ".dxf",
                    "cut through, deburr and check fit",
                ]
            )
        writer.writerow(
            [
                "sleeve",
                1,
                "steel",
                round(p["gauge_mm"] + PLAY, 3),
                "part-sleeve.step",
                "turn OD 6 ID 4.3 mm, unpriced",
            ]
        )
    return sum(r["subtotal_usd_cents"] for r in rows)
