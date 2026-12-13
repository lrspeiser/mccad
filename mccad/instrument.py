"""A generated housing publishes a mounting interface consumed by the panel and joints."""

from dataclasses import dataclass
from itertools import product
from math import pi
from typing import Literal

from pydantic import Field, model_validator

from .assembly import install
from .enclosure import DENSITY, Enclosure, estimates, model
from .joints import EAR_MM, PITCH_MM, add_hardware, joint, orders, place_joint
from .rails import GAUGE, add_rails, added_mass
from .stock import SHEETS
from .validation import Strict

# A joint axis is the centre of the flange bore in the base's local frame.
FLANGE = 14
BORE = 4.5
ORIENTATIONS = {
    "front": (0, 1, 0),
    "right": (90, 0, 1),
    "rear": (180, -1, 0),
    "left": (270, 0, -1),
}


class Site(Strict):
    frame_pitch_x_mm: float = Field(ge=40, le=800, multiple_of=0.004)
    frame_pitch_y_mm: float = Field(ge=40, le=800, multiple_of=0.004)
    exit_side: Literal["front", "right", "rear", "left"]
    cable_offset_mm: float = Field(
        default=0,
        ge=-17,
        le=17,
        multiple_of=0.001,
        description="Along global +X for front/rear, +Y for left/right, from each lane centre",
    )
    channels: int = Field(ge=1, le=2, default=1)
    max_above_mm: float = Field(gt=0, le=500, description="From plate top to the highest screw")
    max_below_mm: float = Field(gt=0, le=500, description="Available space under the plate")
    stack_allowance_mm: float = Field(ge=0.1, le=2, default=0.35, multiple_of=0.001)

    @property
    def spans(self):
        return round(self.frame_pitch_x_mm + 12, 3), round(self.frame_pitch_y_mm + 12, 3)

    @property
    def horizontal(self):
        return self.exit_side in ("front", "rear")

    @property
    def lane(self):
        x, y = self.spans
        return (x / self.channels, y) if self.horizontal else (y / self.channels, x)

    @property
    def port(self):
        sign = 1 if self.exit_side in ("front", "right") else -1
        return round(30 + sign * self.cable_offset_mm, 3)


def bores(s):
    return list(product((-FLANGE / 2, s.width_mm + FLANGE / 2), (10, s.depth_mm - 10)))


def flange_mass(s):
    return 4 * (FLANGE**2 - pi * (BORE / 2) ** 2) * EAR_MM * DENSITY[s.material] * 1e-6


def plate_mass(site, sheet, rail_bolts=0):
    w, d = site.spans
    return (
        (w * d - (2 * (rail_bolts or 2) + 4 * site.channels) * pi * (BORE / 2) ** 2)
        * sheet.thickness_mm
        * sheet.density_kg_m3
        * 1e-6
    )


def flanged(s):
    g = model(s)
    f = g["features"]
    base = g["parts"]["base"]
    for i, (x, y) in enumerate(bores(s)):
        blank, tool, ear, body = [f"foot_{i}_{key}" for key in ("blank", "tool", "ear", "body")]
        f[blank] = {
            "op": "box",
            "origin": [x - FLANGE / 2, y - FLANGE / 2, 0],
            "size": [FLANGE, FLANGE, EAR_MM],
        }
        f[tool] = {"op": "cylinder", "origin": [x, y, -1], "height": EAR_MM + 2, "radius": BORE / 2}
        f[ear] = {"op": "cut", "stock": blank, "tool": tool}
        f[body] = {"op": "fuse", "left": base["body"], "right": ear}
        base["body"] = body
    return g


@dataclass(frozen=True)
class Layout:
    task: object
    candidate: object
    hardware: list[dict]


class Instrument(Strict):
    kind: Literal["instrument.v1"] = "instrument.v1"
    rail_bolts: Literal[0, 2, 3, 4] = Field(default=0, exclude_if=lambda x: not x)
    housing: Enclosure
    site: Site
    sheet_sku: Literal["am-0982", "am-0980", "am-5673", "am-5675"]
    bolt_mm: Literal[10, 12, 14, 16]
    thermal_reserve_c: float = Field(default=0, ge=0, le=30)
    quantity: int = Field(ge=1, le=10000, default=1)

    @property
    def sheet(self):
        return next(v for v in SHEETS if v.sku == self.sheet_sku)

    @property
    def stack(self):
        return joint(self.bolt_mm, self.sheet.thickness_mm, self.site.stack_allowance_mm)

    @model_validator(mode="after")
    def fits(self):
        s, site = self.housing, self.site
        a, b = site.lane
        if s.port_x_mm != site.port:
            raise ValueError("connector misses its requested lane offset")
        if a < s.width_mm + 2 * FLANGE + 24 or b < s.depth_mm + 2 + 24:
            raise ValueError("insufficient frame or tool clearance")
        if s.height_mm + 3.6 > site.max_above_mm:
            raise ValueError("housing exceeds installation height")
        if (
            self.stack["min_tail_mm"] < PITCH_MM
            or self.stack["max_underside_mm"] + (GAUGE if self.rail_bolts else 0)
            > site.max_below_mm
        ):
            raise ValueError("bolt cannot engage nut within underside clearance")
        return self

    def layout(self):
        from .mounting import Footprint, Mount, MountingPlate, hole_pattern, min_web

        s, site = self.housing, self.site
        w, d = site.spans
        angle, _, _ = ORIENTATIONS[site.exit_side]
        devices, positions = [], []
        for index in range(site.channels):
            key = f"unit_{index + 1}"
            device = Footprint(
                id=key,
                width_mm=s.width_mm + 2 * FLANGE,
                depth_mm=s.depth_mm + 2,
                mounts=[Mount(x_mm=x + FLANGE, y_mm=y + 2, shank_mm=4) for x, y in bores(s)],
            )
            devices.append(device)
            a, b = device.width_mm, device.depth_mm
            center = (index + 0.5) * site.lane[0]
            if site.horizontal:
                cx, cy = center, d / 2
            else:
                cx, cy = w / 2, center
                a, b = b, a
            positions.append(
                {
                    "id": key,
                    "x_mm": round(cx - a / 2, 3),
                    "y_mm": round(cy - b / 2, 3),
                    "width_mm": a,
                    "depth_mm": b,
                    "rotation_deg": angle,
                }
            )
        panel = MountingPlate(
            kind="mount_equipment.v1",
            devices=devices,
            max_width_mm=w,
            max_depth_mm=d,
            min_thickness_mm=self.sheet.thickness_mm,
            max_thickness_mm=self.sheet.thickness_mm,
            material=self.sheet.material,
            max_mass_g=100000,
            quantity=self.quantity,
            max_stock_usd_cents=1000000000,
        )
        geometry = {"width_mm": w, "depth_mm": d, "placements": positions}
        if self.rail_bolts:
            geometry["rail_bolts"] = self.rail_bolts
        holes = hole_pattern(geometry, {v.id: v for v in devices}, panel.radial_allowance_mm)
        trial = next(
            panel.resolve_sheet(
                geometry,
                self.sheet,
                holes,
                w * d - len(holes) * pi * (BORE / 2) ** 2,
                min_web(w, d, holes, panel.radial_allowance_mm),
            )
        )
        if not all(c.evidence()["passed"] for c in trial.checks):
            raise ValueError("generated panel violates stock or interface limits")
        items = orders(self.bolt_mm, self.quantity * (4 * site.channels + 2 * self.rail_bolts))
        trial.parameters["purchase_usd_cents"] += sum(row["subtotal_usd_cents"] for row in items)
        return Layout(panel, trial, items)

    def graph(self):
        from .mounting import plate_graph

        layout = self.layout().candidate.parameters
        g = plate_graph(layout)
        g["frames"] = {}
        instances = {}
        add_hardware(g, self.bolt_mm)
        if self.rail_bolts:
            add_rails(g, self)
        _, c, s = ORIENTATIONS[self.site.exit_side]
        for pos in layout["placements"]:
            name = pos["id"]
            x = pos["x_mm"] + pos["width_mm"] / 2
            y = pos["y_mm"] + pos["depth_mm"] / 2
            u, v = self.housing.width_mm / 2, self.housing.depth_mm / 2 - 1
            # The front connector projects 2 mm beyond the tray.
            t = self.sheet.thickness_mm
            instances[name] = {
                "origin": [round(x - c * u + s * v, 3), round(y - s * u - c * v, 3), t],
                "rotation": [[c, -s, 0], [s, c, 0], [0, 0, 1]],
            }
            for i, xy in enumerate(bores(self.housing)):
                place_joint(g, name, i, xy, t)
        install(g, flanged(self.housing), "case_", instances)
        return g

    def metrics(self):
        m = estimates(self.housing, mounted=True)
        m["mounted_unit_mass_g"] = (
            m["mass_g"] + flange_mass(self.housing) + 4 * self.stack["mass_g"]
        )
        m["plate_mass_g"] = plate_mass(self.site, self.sheet, self.rail_bolts)
        if self.rail_bolts:
            m["host_mass_g"] = added_mass(self.site, self.rail_bolts, self.stack)
        m["system_mass_g"] = (
            m["plate_mass_g"]
            + m.get("host_mass_g", 0)
            + self.site.channels * m["mounted_unit_mass_g"]
        )
        m["reference_enclosure_mass_g"] = m["mass_g"]
        m["mass_g"] = m["system_mass_g"]
        m["planning_limit_c"] = self.housing.max_surface_c - self.thermal_reserve_c
        return m
