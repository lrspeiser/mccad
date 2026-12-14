"""Raise a freestanding display behind an open laptop. All lengths are millimetres."""

import csv
import json
from itertools import product
from math import pi
from typing import Literal

from pydantic import Field

from .api import worker
from .packages import save
from .requirements import Candidate, Check, Requirement
from .revisions import Custom
from .strength import StandLoads, evaluate
from .study import G

# Reference averages, longitudinal elastic modulus in MPa and density in kg/m³.
WOODS = {
    "walnut": (11590, 610, "https://www.wood-database.com/black-walnut/"),
    "ash": (12000, 675, "https://www.wood-database.com/white-ash/"),
    "maple": (12620, 705, "https://www.wood-database.com/hard-maple/"),
}
STYLES = ("panel", "round", "bridge")
SEAT = 4
ALLOW = 0.1
INSET = 25
STOCK = (16, 19, 22, 25)


class Riser(Requirement):
    kind: Literal["raise_display.v1"]
    display_width_mm: float = Field(gt=0, le=1500)
    display_depth_mm: float = Field(gt=0, le=800)
    display_mass_kg: float = Field(gt=0, le=30)
    housing_bottom_mm: float = Field(
        ge=0, le=500, description="Upright display bottom above its support surface"
    )
    laptop_top_mm: float = Field(
        gt=0, le=500, description="Top of the open laptop measured above the desk"
    )
    min_gap_mm: float = Field(ge=0, le=100)
    allowance_mm: float = Field(ge=0, le=50)
    edge_margin_mm: float = Field(default=10, ge=0, le=80)
    max_sag_mm: float = Field(gt=0, le=5)
    max_width_mm: float = Field(gt=0, le=1500)
    max_depth_mm: float = Field(gt=0, le=800)
    loads: StandLoads = Field(default_factory=StandLoads)
    style: Literal["any", "panel", "round", "bridge"] = "any"
    wood: Literal["any", "walnut", "ash", "maple"] = "any"
    compare_by = ("style", "wood")
    architecture_key = "style"
    objectives = ("lift_mm", "mass_g", "predicted_sag_mm")
    limitations = (
        "For an upright centered display on a level surface with the laptop in front. Input dimensions and reserve require measurement.",
        "Simple longitudinal beam screen under static gravity including deck weight. No grade, glue, joint, stability, impact or creep qualification.",
        "Three glued boards, two through dadoes. Nominal pattern only. Verify clearances and stock before fabrication.",
    )

    def candidates(self):
        styles = STYLES if self.style == "any" else (self.style,)
        woods = WOODS if self.wood == "any" else (self.wood,)
        for w, d, g, wood in product([620, 660, 700, 740], [180, 200, 230, 260], STOCK, woods):
            modulus, rho, _ = WOODS[wood]
            span = w - 2 * INSET - g
            # Use the reduced section above the two dadoes over the full span.
            rigidity = modulus * d * (g - SEAT) ** 3 / 12
            load = self.display_mass_kg * G
            q = rho * G * g * d * 1e-9
            sag = load * span**3 / (48 * rigidity) + 5 * q * span**4 / (384 * rigidity)
            deck_volume = w * d * g - 2 * d * SEAT * (g + 2 * ALLOW)
            for h in range(120, 211, 5):
                side_h = h - g + SEAT
                radius = int(min(side_h, d) * 0.31)
                gap = h + self.housing_bottom_mm - self.laptop_top_mm - self.allowance_mm - sag
                checks = [
                    Check("width_mm", w, self.max_width_mm),
                    Check("depth_mm", d, self.max_depth_mm),
                    Check(
                        "width_margin_mm",
                        (w - self.display_width_mm) / 2,
                        self.edge_margin_mm,
                        True,
                    ),
                    Check(
                        "depth_margin_mm",
                        (d - self.display_depth_mm) / 2,
                        self.edge_margin_mm,
                        True,
                    ),
                    Check("loaded_gap_mm", gap, self.min_gap_mm, True),
                    Check("deck_sag_mm", sag, self.max_sag_mm),
                ]
                for style in styles:
                    removed = {
                        "panel": 0,
                        "round": pi * radius**2,
                        "bridge": (d - 76) * (side_h - 55),
                    }[style]
                    mass = (deck_volume + 2 * g * (side_h * d - removed)) * rho * 1e-6
                    params = {
                        "style": style,
                        "wood": wood,
                        "width_mm": w,
                        "depth_mm": d,
                        "lift_mm": h,
                        "stock_mm": g,
                        "side_height_mm": side_h,
                        "span_mm": span,
                        "radius_mm": radius if style == "round" else 0,
                    }
                    _, _, extra = evaluate(
                        self,
                        mass_g=mass,
                        d=d,
                        g=g,
                        net=g - SEAT,
                        span=span,
                        h=h,
                        modulus=modulus,
                        density=rho,
                    )
                    yield Candidate(
                        params,
                        [*checks, *extra, Check("mass_g", mass, self.max_mass_g)],
                        (h, mass, sag),
                    )

    def source(self, trial):
        p = trial.parameters
        w, d, g, h = (p[k + "_mm"] for k in ("width", "depth", "stock", "side_height"))
        f = {}

        def box(key, origin, size):
            f[key] = {"op": "box", "origin": origin, "size": size}
            return key

        def cut(key, stock, tool):
            f[key] = {"op": "cut", "stock": stock, "tool": tool}
            return key

        top = box("blank", [0, 0, 0], [w, d, g])
        side = box("side_blank", [0, 0, 0], [d, h, g])
        if p["style"] == "round":
            f["window"] = {
                "op": "cylinder",
                "origin": [d / 2, h / 2, -1],
                "radius": p["radius_mm"],
                "height": g + 2,
            }
            side = cut("round_end", side, "window")
        elif p["style"] == "bridge":
            side = cut("bridge_end", side, box("window", [38, -1, -1], [d - 76, h - 54, g + 2]))
        occ = {"deck": {"part": "deck", "origin": [0, 0, h - SEAT]}}
        for key, x in [("left", INSET), ("right", w - INSET - g)]:
            slot = box(
                key + "_tool", [round(x - ALLOW, 3), -1, -1], [g + 2 * ALLOW, d + 2, SEAT + 1]
            )
            top = cut(key + "_dado", top, slot)
            occ[key] = {
                "part": "end",
                "origin": [x, 0, 0],
                "rotation": [[0, 0, 1], [1, 0, 0], [0, 1, 0]],
            }
        parts = {
            k: {"body": body, "density_kg_m3": WOODS[p["wood"]][1]}
            for k, body in [("deck", top), ("end", side)]
        }
        return Custom(
            kind="custom.v1",
            graph={
                "unit": "mm",
                "version": "model.v1",
                "features": f,
                "parts": parts,
                "occurrences": occ,
            },
        )

    def verify(self, root, trial, built):
        p = trial.parameters
        e, rho, url = WOODS[p["wood"]]
        save(
            root,
            "load.json",
            {
                "requirement": self.model_dump(),
                "design": p,
                "longitudinal_mpa": e,
                "density_kg_m3": rho,
                "reference": url,
                "limitations": list(self.limitations),
            },
        )
        worker("stand_check", root)
        result = json.loads((root / "fit.json").read_text())
        built["fit"] = result
        stress = json.loads((root / "stress.json").read_text())
        built["stress"] = stress
        extra = [
            Check(row["metric"], row["actual"], row["limit"], row["operator"] == ">=")
            for row in stress["additional_checks"]
        ]
        with (root / "cut-list.csv").open("w", newline="") as out:
            wr = csv.writer(out, lineterminator="\n")
            wr.writerow(
                ["part", "count", "material", "length_mm", "width_mm", "thickness_mm", "operation"]
            )
            wr.writerow(
                [
                    "deck",
                    1,
                    p["wood"],
                    p["width_mm"],
                    p["depth_mm"],
                    p["stock_mm"],
                    "grain along length, two 4 mm deep dadoes on underside",
                ]
            )
            wr.writerow(
                [
                    "end",
                    2,
                    p["wood"],
                    p["depth_mm"],
                    p["side_height_mm"],
                    p["stock_mm"],
                    "match end.dxf, dry fit and verify bond before use",
                ]
            )
        return [
            *extra,
            Check("mass_error_g", abs(built["mass_g"] - trial.score[1]), 1e-4),
            Check("beam_error_mm", abs(result["sag_mm"] - trial.score[2]), 1e-6),
            Check("loaded_gap_mm", result["loaded_gap_mm"], self.min_gap_mm, True),
            Check("sag_mm", result["sag_mm"], self.max_sag_mm),
            Check("edge_margin_mm", min(result["edge_margins_mm"]), self.edge_margin_mm, True),
            Check("nominal_seats", result["seats"], 2, True),
        ]
