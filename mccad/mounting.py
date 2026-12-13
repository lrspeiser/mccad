"""Arrange equipment footprints on a plate and select stock for the required batch."""

import csv
import json
from collections import Counter
from itertools import combinations, permutations, product
from math import hypot, pi
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import worker
from .packages import save, sha
from .plate_drawing import drawing
from .rails import points
from .requirements import Candidate, Check, Requirement
from .revisions import Custom
from .stock import DEVICES, SHEETS, parts_catalog
from .study import digest
from .validation import Strict

MM = Annotated[float, Field(gt=0, le=1200, multiple_of=0.001)]
DRILLS_MM = (2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7, 8, 9, 10)
RIM_MM = 12


class Mount(Strict):
    x_mm: MM
    y_mm: MM
    shank_mm: float = Field(ge=1, le=8, description="Maximum shank diameter")


class Footprint(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")
    width_mm: MM
    depth_mm: MM
    mounts: list[Mount] = Field(min_length=2, max_length=8)
    allow_quarter_turn: bool = True

    @model_validator(mode="after")
    def inside(self):
        if self.id == "frame":
            raise ValueError("frame is reserved for the four plate mounts")
        for hole in self.mounts:
            if hole.x_mm >= self.width_mm or hole.y_mm >= self.depth_mm:
                raise ValueError("mount coordinates must lie inside footprint")
        return self


class CatalogDevice(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")
    sku: Literal["REV-11-1850", "REV-11-1852", "4296"]
    service_margin_mm: float = Field(ge=5, le=150, multiple_of=0.001, default=10)
    allow_quarter_turn: bool = True
    supply: Literal["buy", "on_hand"]

    def resolve(self):
        device = DEVICES[self.sku]
        extra = self.service_margin_mm
        return Footprint(
            id=self.id,
            width_mm=round(device.width_mm + 2 * extra, 3),
            depth_mm=round(device.depth_mm + 2 * extra, 3),
            mounts=[
                Mount(
                    x_mm=round(extra + device.first_x_mm + i * device.pitch_x_mm, 3),
                    y_mm=round(extra + device.first_y_mm + j * device.pitch_y_mm, 3),
                    shank_mm=device.assumed_shank_mm,
                )
                for j, i in product(range(2), repeat=2)
            ],
            allow_quarter_turn=self.allow_quarter_turn,
        )


def materials(devices, quantity, sheet, nest):
    counts = Counter(d.sku for d in devices if isinstance(d, CatalogDevice) and d.supply == "buy")
    items = [
        sheet
        | {
            "description": sheet["material"] + " " + sheet["nominal_in"] + " in",
            "quantity": nest["sheets"],
        }
    ]
    items.extend(
        DEVICES[sku].record() | {"quantity": count * quantity}
        for sku, count in sorted(counts.items())
    )
    for line in items:
        line["subtotal_usd_cents"] = line["quantity"] * line["price_usd_cents"]
    return items


def layouts(devices, gap):
    """Enumerate all orders, row breaks and permitted quarter turns without moving the datum."""
    for order in permutations(devices):
        for turns in product(*[(0, 90) if d.allow_quarter_turn else (0,) for d in order]):
            for breaks in product((False, True), repeat=len(order) - 1):
                x = y = RIM_MM
                right = row = 0
                placements = []
                for i, (d, angle) in enumerate(zip(order, turns, strict=True)):
                    if i and breaks[i - 1]:
                        x, y, row = RIM_MM, y + row + gap, 0
                    w, h = (d.depth_mm, d.width_mm) if angle else (d.width_mm, d.depth_mm)
                    placements.append(
                        {
                            "id": d.id,
                            "x_mm": round(x, 3),
                            "y_mm": round(y, 3),
                            "width_mm": w,
                            "depth_mm": h,
                            "rotation_deg": angle,
                        }
                    )
                    right, row = max(right, x + w), max(row, h)
                    x += w + gap
                yield {
                    "width_mm": round(right + RIM_MM, 3),
                    "depth_mm": round(y + row + RIM_MM, 3),
                    "placements": placements,
                }


def hole_pattern(layout, devices, allowance):
    w, d = layout["width_mm"], layout["depth_mm"]
    holes = []

    def add(ref, x, y, shank):
        drill = next(d for d in DRILLS_MM if d >= round(shank + 2 * (allowance + 0.1), 9))
        holes.append(
            {
                "device": ref,
                "x_mm": round(x, 3),
                "y_mm": round(y, 3),
                "diameter_mm": drill,
                "shank_mm": shank,
            }
        )

    for x, y in points(w, d, layout.get("rail_bolts", 2)):
        add("frame", x, y, 4)
    for placement in layout["placements"]:
        device = devices[placement["id"]]
        for mount in device.mounts:
            x, y = mount.x_mm, mount.y_mm
            match placement["rotation_deg"]:
                case 0:
                    pass
                case 90:
                    x, y = device.depth_mm - y, x
                case 180:
                    x, y = device.width_mm - x, device.depth_mm - y
                case 270:
                    x, y = y, device.width_mm - x
                case _:
                    raise ValueError("unexpected angle")
            add(device.id, placement["x_mm"] + x, placement["y_mm"] + y, mount.shank_mm)
    return holes


def min_web(w, d, holes, allowance):
    """Each hole boundary and the finished edge may consume the specified allowance."""
    bores = [(h["x_mm"], h["y_mm"], h["diameter_mm"] / 2) for h in holes]
    edge = min(min(x, w - x, y, d - y) - r for x, y, r in bores)
    between = min(hypot(x - u, y - v) - r - s for (x, y, r), (u, v, s) in combinations(bores, 2))
    return round(min(edge, between) - 2 * allowance, 9)


def plate_graph(params):
    t = params["sheet"]["thickness_mm"]
    features = {
        "blank": {
            "op": "box",
            "origin": [0, 0, 0],
            "size": [params["width_mm"], params["depth_mm"], t],
        }
    }
    body = "blank"
    for i, hole in enumerate(params["holes"]):
        drill, cut = f"tool_{i}", f"cut_{i}"
        features[drill] = {
            "op": "cylinder",
            "origin": [hole["x_mm"], hole["y_mm"], -1],
            "radius": hole["diameter_mm"] / 2,
            "height": round(t + 2, 3),
        }
        features[cut] = {"op": "cut", "stock": body, "tool": drill}
        body = cut
    return {
        "unit": "mm",
        "version": "model.v1",
        "features": features,
        "parts": {"plate": {"body": body, "density_kg_m3": params["sheet"]["density_kg_m3"]}},
        "occurrences": {"plate": {"part": "plate", "origin": [0, 0, 0]}},
    }


class MountingPlate(Requirement):
    kind: Literal["mount_equipment.v1"]
    devices: list[Footprint | CatalogDevice] = Field(min_length=1, max_length=4)
    max_width_mm: MM
    max_depth_mm: MM
    min_thickness_mm: MM
    max_thickness_mm: MM = 8
    gap_mm: float = Field(ge=1, le=100, multiple_of=0.001, default=6)
    min_web_mm: float = Field(ge=0.5, le=10, default=1.5)
    radial_allowance_mm: float = Field(ge=0.05, le=0.8, multiple_of=0.001, default=0.15)
    material: Literal["clear_pc", "6061_t6", "either"]
    quantity: int = Field(ge=1, le=10000, default=1)
    max_stock_usd_cents: int = Field(ge=1, le=1000000000)

    max_purchase_usd_cents: int | None = Field(default=None, ge=1, le=1000000000)

    objectives = ("batch_stock_usd_cents", "plate_mass_g", "blank_area_mm2")
    limitations = (
        "Scope covers a flat plate only. Equipment, frame, spacers, fasteners and loads are external.",
        "Rectangles must include service, cable and tool clearances. No strength or vibration rating.",
        "Stock sizes and mass are nominal. Recheck sheet tolerances, tools and vendor availability.",
        "Rectangular batch layout with one cutting orientation. Price excludes labor, tax and shipping.",
    )

    @model_validator(mode="after")
    def unique(self):
        if any(d.id == "frame" for d in self.devices):
            raise ValueError("frame is reserved")
        if len({d.id for d in self.devices}) != len(self.devices):
            raise ValueError("duplicate device ID")
        if self.min_thickness_mm > self.max_thickness_mm:
            raise ValueError("empty thickness range")
        return self

    def resolve(self):
        return [d.resolve() if isinstance(d, CatalogDevice) else d for d in self.devices]

    def candidates(self):
        resolved = self.resolve()
        devices = {d.id: d for d in resolved}
        for layout in layouts(resolved, self.gap_mm):
            w, d = layout["width_mm"], layout["depth_mm"]
            holes = hole_pattern(layout, devices, self.radial_allowance_mm)
            area = w * d - sum(pi * (h["diameter_mm"] / 2) ** 2 for h in holes)
            web = min_web(w, d, holes, self.radial_allowance_mm)
            for sheet in SHEETS:
                yield from self.resolve_sheet(layout, sheet, holes, area, web)

    def resolve_sheet(self, layout, sheet, holes, area, web):
        w, d = layout["width_mm"], layout["depth_mm"]
        if self.material not in ("either", sheet.material):
            return
        nest = sheet.nest(w, d, self.quantity)
        mass = area * sheet.thickness_mm * sheet.density_kg_m3 / 1e6
        total = nest["subtotal_usd_cents"]
        items = materials(self.devices, self.quantity, sheet.record(), nest)
        cost = sum(line["subtotal_usd_cents"] for line in items)
        budget = (
            []
            if self.max_purchase_usd_cents is None
            else [Check("purchase_usd_cents", cost, self.max_purchase_usd_cents)]
        )
        yield Candidate(
            layout
            | {
                "holes": holes,
                "sheet": sheet.record(),
                "cut_plan": nest,
                "purchase_usd_cents": cost,
            },
            [
                Check("width_mm", w, self.max_width_mm),
                Check("depth_mm", d, self.max_depth_mm),
                Check("web_mm", web, self.min_web_mm, True),
                Check("thickness_mm", sheet.thickness_mm, self.min_thickness_mm, True),
                Check("thickness_mm", sheet.thickness_mm, self.max_thickness_mm),
                Check("sheet_capacity", nest["per_sheet"], 1, True),
                Check("plate_mass_g", mass, self.max_mass_g),
                Check("batch_stock_usd_cents", total, self.max_stock_usd_cents),
                *budget,
            ],
            (total, mass, w * d),
        )

    def source(self, trial):
        return Custom(kind="custom.v1", graph=plate_graph(trial.parameters))

    def verify(self, root, trial, built):
        return self.outputs(root, trial.parameters, built["mass_g"], trial.score[1])

    def outputs(self, root, p, mass_g, expected_mass_g, hardware=()):
        save(root, "layout.json", p)
        save(
            root,
            "equipment.json",
            self.model_dump() | {"devices": [d.model_dump() for d in self.resolve()]},
        )
        save(root, "stock.json", parts_catalog())
        worker("plate_check", root)
        result = json.loads((root / "inspection.json").read_text())
        if result["step_sha256"] != sha(root / "part-plate.step") or result[
            "layout_sha256"
        ] != digest(p):
            raise RuntimeError("plate inspection evidence mismatch")
        sheet, nest = p["sheet"], p["cut_plan"]
        (root / "layout.svg").write_text(drawing(p, self, mass_g))
        items = materials(self.devices, self.quantity, sheet, nest) + list(hardware)
        with (root / "buy.csv").open("w", newline="") as fp:
            columns = [
                "vendor",
                "sku",
                "description",
                "unit",
                "quantity",
                "price_usd_cents",
                "subtotal_usd_cents",
                "observed",
                "url",
                "status",
                "pieces_needed",
                "pieces_extra",
            ]
            rows = csv.DictWriter(fp, fieldnames=columns, extrasaction="ignore")
            rows.writeheader()
            rows.writerows(items)
        with (root / "drill.csv").open("w", newline="") as fp:
            rows = csv.DictWriter(fp, fieldnames=list(p["holes"][0]))
            rows.writeheader()
            rows.writerows(p["holes"])
        return [
            Check("relative_mass_error", abs(mass_g / expected_mass_g - 1), 1e-6),
            Check("hole_location_error_mm", result["max_error_mm"], 1e-5),
            Check("min_radial_fit_mm", result["min_radial_fit_mm"], 0.1, True),
            Check("min_finished_web_mm", result["min_web_mm"], self.min_web_mm, True),
        ]
