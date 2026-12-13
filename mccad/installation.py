"""Co-design of installed circuits, housings, panel stock and attachment hardware."""

import csv
from typing import Literal

from pydantic import Field

from .enclosure import estimates
from .housing import BoardDuty
from .instrument import FLANGE, Instrument, Site, flange_mass, plate_mass
from .joints import PITCH_MM, SCREWS, joint, orders
from .packages import save, sha
from .rails import GAUGE, added_mass
from .requirements import Candidate, Check, Requirement
from .sequence import instrument_sequence
from .stock import SHEETS


class Installation(Requirement):
    kind: Literal["install_instruments.v1"]
    site: Site
    rail_options: list[Literal[2, 3, 4]] = Field(
        exclude_if=lambda x: not x,
        default_factory=list,
        max_length=3,
        description="Allowed bolts per 12 x 3 mm backing strip on each X edge. Empty means an external four-point frame.",
    )
    circuit: BoardDuty
    thermal_reserve_c: float = Field(
        default=0, ge=0, le=30, description="Additional margin below the surface limit"
    )
    panel_material: Literal["clear_pc", "6061_t6", "either"]
    min_panel_mm: float = Field(gt=0, le=25, description="Minimum nominal plate thickness")
    housing_material: Literal["polymer", "aluminum"] = "polymer"
    quantity: int = Field(ge=1, le=10000, default=1)
    max_listed_usd_cents: int = Field(
        gt=0, le=1000000000, description="Stock and mounting hardware only"
    )

    objectives = ("installed_mass_g", "batch_listed_usd_cents", "surface_c")
    requires_spice = True
    limitations = (
        "Reference PCBs and internal screw, chip and connector envelopes. Cables and supporting machine excluded. Optional backing strips use on-hand stock.",
        "Catalog fasteners use smooth thread envelopes and effective mass. No thread, clamp force, strength or vibration qualification.",
        "One steady isothermal balance and DC deck per identical channel. Base cooling, plate conduction and interactions excluded.",
        "Price cap covers listed sheets and attachment hardware. Open items and fabrication remain unpriced.",
    )

    def supply(self, count):
        """A longer screw has higher mass, pack cost and protrusion. Keep the shortest reaching the nut."""
        for sheet in SHEETS:
            if self.panel_material not in ("either", sheet.material):
                continue
            nest = sheet.nest(*self.site.spans, self.quantity)
            t = sheet.thickness_mm
            variants = [joint(n, t, self.site.stack_allowance_mm) for n in sorted(SCREWS)]
            selected = next((k for k in variants if k["min_tail_mm"] >= PITCH_MM), variants[-1])
            rows = orders(
                selected["length_mm"], (4 * self.site.channels + 2 * count) * self.quantity
            )
            cost = nest["subtotal_usd_cents"] + sum(row["subtotal_usd_cents"] for row in rows)
            yield (
                sheet,
                count,
                selected,
                cost,
                [
                    Check("sheet_capacity", nest["per_sheet"], 1, True),
                    Check("panel_mm", t, self.min_panel_mm, True),
                    Check("min_bolt_tail_mm", selected["min_tail_mm"], PITCH_MM, True),
                    Check(
                        "max_underside_mm",
                        selected["max_underside_mm"] + (GAUGE if count else 0),
                        self.site.max_below_mm,
                    ),
                    Check("listed_usd_cents", cost, self.max_listed_usd_cents),
                ],
            )

    def candidates(self):
        supply = [v for count in sorted(set(self.rail_options) or {0}) for v in self.supply(count)]
        horizontal, vertical = self.site.lane
        for s in self.circuit.options(self.housing_material, self.site.port):
            m = estimates(s, mounted=True)
            envelope = [
                Check("lane_required_mm", s.width_mm + 2 * FLANGE + 24, horizontal),
                Check("cross_lane_required_mm", s.depth_mm + 2 + 24, vertical),
                Check("above_mm", s.height_mm + 3.6, self.site.max_above_mm),
                *self.circuit.limits(m["sense_v"], m["surface_c"]),
                Check(
                    "planning_surface_c",
                    m["surface_c"],
                    self.circuit.max_surface_c - self.thermal_reserve_c,
                ),
            ]
            for sheet, count, stack, cost, limits in supply:
                mass = (
                    plate_mass(self.site, sheet, count)
                    + added_mass(self.site, count, stack)
                    + self.site.channels * (m["mass_g"] + flange_mass(s) + 4 * stack["mass_g"])
                )
                yield Candidate(
                    {
                        "kind": "instrument.v1",
                        **({"rail_bolts": count} if count else {}),
                        "thermal_reserve_c": self.thermal_reserve_c,
                        "site": self.site.model_dump(),
                        "housing": s.model_dump(),
                        "quantity": self.quantity,
                        "sheet_sku": sheet.sku,
                        "bolt_mm": stack["length_mm"],
                    },
                    [*envelope, *limits, Check("installed_mass_g", mass, self.max_mass_g)],
                    (mass, cost, m["surface_c"]),
                )

    def source(self, trial):
        return Instrument.model_validate(trial.parameters)

    def verify(self, root, trial, built):
        result = built["installation"]
        spice = built["spice"]
        return [
            Check("installed_mass_error_fraction", abs(built["mass_g"] / trial.score[0] - 1), 1e-6),
            Check("price_difference_cents", abs(result["listed_usd_cents"] - trial.score[1]), 0),
            Check("listed_usd_cents", result["listed_usd_cents"], self.max_listed_usd_cents),
            *self.circuit.limits(spice["sense_v"], spice["surface_c"]),
            Check(
                "planning_surface_c",
                spice["surface_c"],
                self.circuit.max_surface_c - self.thermal_reserve_c,
            ),
        ]


def issue(spec: Instrument, root, prop, plan):
    """Produce all installation-specific outputs for both synthesis and revision builds."""
    site = spec.site
    layout = spec.layout()
    installed = prop["interfaces"]
    checks = layout.task.outputs(
        root,
        layout.candidate.parameters,
        prop["occurrences"]["plate"]["mass_g"],
        layout.candidate.score[1],
        layout.hardware,
    )
    checks.extend(
        [
            Check(
                "planning_surface_c",
                spec.metrics()["surface_c"],
                spec.housing.max_surface_c - spec.thermal_reserve_c,
            ),
            Check("access_obstructions", len(installed["obstructions"]), 0),
            Check("installed_above_mm", round(installed["max_above_mm"], 6), site.max_above_mm),
            Check(
                "installed_below_mm",
                round(installed["max_below_mm"] + site.stack_allowance_mm, 6),
                site.max_below_mm,
            ),
            Check(
                "installed_tail_mm",
                round(min(j["tail_mm"] for j in installed["joints"]) - site.stack_allowance_mm, 6),
                PITCH_MM,
                True,
            ),
        ]
    )
    evidence = [c.evidence() for c in checks]
    with (root / "buy.csv").open(newline="") as fp:
        listed = sum(int(r["subtotal_usd_cents"]) for r in csv.DictReader(fp))
    if listed != layout.candidate.parameters["purchase_usd_cents"]:
        raise ArithmeticError("procurement total changed")
    save(root, "sequence.json", instrument_sequence(plan))
    units = site.channels * spec.quantity
    summary = {
        "channels": site.channels,
        "joints": len(installed["joints"]),
        "listed_usd_cents": listed,
        "checks": evidence,
        "failed": [e["metric"] for e in evidence if not e["passed"]],
    }
    save(
        root,
        "installation.json",
        summary
        | {
            "site": site.model_dump(),
            "stack": spec.stack,
            "screw_options": [
                joint(n, spec.sheet.thickness_mm, site.stack_allowance_mm) for n in SCREWS
            ],
            "inspection": installed,
            "plate_to_frame": [
                h for h in layout.candidate.parameters["holes"] if h["device"] == "frame"
            ],
            "world_frames": plan["frame_poses"],
            "assembly_step_sha256": sha(root / "assembly.step"),
            "assembly_order": [
                "Confirm external frame and openings. Fabricate plate and housings.",
                "Place populated boards vertically into open trays. Fit internal screws and lids.",
                "Align flange holes to panel. Fit top washer and screw, then lower washer and nut before framing.",
                *(
                    [
                        "Align each rail below the panel and add the frame joints before connecting J1."
                    ]
                    if spec.rail_bolts
                    else []
                ),
                "Review underside and plug clearances against actual frame before installation.",
            ],
        },
    )
    with (root / "make.csv").open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["item", "quantity", "file", "material_or_review"])
        writer.writerows(
            [
                ["panel", spec.quantity, "plate.dxf", spec.sheet.sku],
                *(
                    [["backing strip", 2 * spec.quantity, "rail.dxf", "6061-T6 on hand, 12 x 3 mm"]]
                    if spec.rail_bolts
                    else []
                ),
                ["flanged base", units, "part-case_base.step", spec.housing.material],
                ["lid with tab", units, "part-case_lid.step", spec.housing.material],
                [
                    "PCB",
                    units,
                    "board.kicad_pcb",
                    "reference only, review fabrication and assembly",
                ],
            ]
        )
    save(
        root,
        "open-items.json",
        {
            "scope": "Items outside buy.csv and the nominal geometry require review before fabrication.",
            "batch": [
                {"item": "internal screws and thread design", "count": units * 8},
                {"item": "J1 connector and mating cable", "count": units},
                {"item": spec.housing.divider, "pairs": units},
                *(
                    [
                        {
                            "item": "rigid machine interfaces for backing strips",
                            "count": 2 * spec.quantity,
                        }
                    ]
                    if spec.rail_bolts
                    else [{"item": "plate to frame hardware sets", "count": 4 * spec.quantity}]
                ),
            ],
            "fabrication": "Check stock tolerance, mounting loads, driver diameter, PCB rules and actual assembly fit.",
        },
    )
    return summary
