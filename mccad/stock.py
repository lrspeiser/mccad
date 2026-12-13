"""Small public catalog snapshot. Never treats a listed price as a quote or places orders."""

from dataclasses import asdict, dataclass

from .joints import NUT, SCREWS, WASHER
from .rivets import RIVETS

# Measured in millimetres. Plan conservatively for undersize stock and edge trimming.
SHEET_RESERVE_MM = 7
EDGE_TRIM_MM = 5
KERF_MM = 3
OBSERVED = "2026-12-12"
BASE = "https://andymark.com/products/"


@dataclass(frozen=True)
class Sheet:
    sku: str
    material: str
    nominal_in: str
    thickness_mm: float
    density_kg_m3: int
    width_mm: float
    depth_mm: float
    price_usd_cents: int
    url: str

    def nest(self, width_mm, depth_mm, quantity):
        # Count using the compiler's integer micron grid to avoid a marginal extra blank.
        def along(stock, part):
            usable = round(stock * 1000) - (SHEET_RESERVE_MM + 2 * EDGE_TRIM_MM) * 1000
            return (usable + KERF_MM * 1000) // (round(part * 1000) + KERF_MM * 1000)

        options = []
        for rotation, w, d in [(0, width_mm, depth_mm), (90, depth_mm, width_mm)]:
            cols, rows = along(self.width_mm, w), along(self.depth_mm, d)
            options.append((cols * rows, -rotation, cols, rows))
        capacity, angle, cols, rows = max(options)
        sheets = (quantity + capacity - 1) // capacity if capacity else 0
        return {
            "rotation_deg": -angle,
            "columns": cols,
            "rows": rows,
            "per_sheet": capacity,
            "quantity": quantity,
            "sheets": sheets,
            "subtotal_usd_cents": sheets * self.price_usd_cents,
            "kerf_mm": KERF_MM,
            "trim_each_edge_mm": EDGE_TRIM_MM,
            "reserve_per_axis_mm": SHEET_RESERVE_MM,
        }

    def record(self):
        return asdict(self) | {
            "vendor": "AndyMark",
            "observed": OBSERVED,
            "unit": "sheet",
            "status": "reference price only, recheck price, availability, dimensions and tolerances",
            "density_basis": "model assumption",
        }


PC = BASE + "24-in-x-24-in-polycarbonate-sheets?variant="
AL = BASE + "47-in-x-24-in-aluminum-sheets?variant="
SHEETS = (
    Sheet("am-0982", "clear_pc", "0.060", 1.524, 1200, 609.6, 609.6, 1900, PC + "44495445983404"),
    Sheet("am-0980", "clear_pc", "0.118", 2.997, 1200, 609.6, 609.6, 3200, PC + "44495446081708"),
    Sheet("am-5673", "6061_t6", "0.125", 3.175, 2700, 1193.8, 609.6, 19800, AL + "44880816111788"),
    Sheet("am-5675", "6061_t6", "0.250", 6.35, 2700, 1193.8, 609.6, 33100, AL + "44880816177324"),
)


@dataclass(frozen=True)
class Equipment:
    vendor: str
    sku: str
    description: str
    price_usd_cents: int
    url: str
    drawing: str
    width_mm: float
    depth_mm: float
    first_x_mm: float
    first_y_mm: float
    pitch_x_mm: float
    pitch_y_mm: float
    assumed_shank_mm: float

    def record(self):
        return asdict(self) | {
            "unit": "each",
            "observed": OBSERVED,
            "status": "reference only, confirm hardware revision and quote",
        }


# Orientations follow the manufacturer top views. Origin at lower left, +Y up.
DEVICES = {
    d.sku: d
    for d in (
        Equipment(
            "REV Robotics",
            "REV-11-1850",
            "Power Distribution Hub",
            25000,
            "https://www.revrobotics.com/rev-11-1850/",
            "https://www.revrobotics.com/content/docs/REV-11-1850-DR.pdf",
            111.1,
            227.1,
            4.8,
            6.4,
            101.6,
            215.9,
            4,
        ),
        Equipment(
            "REV Robotics",
            "REV-11-1852",
            "Pneumatic Hub",
            9000,
            "https://www.revrobotics.com/rev-11-1852/",
            "https://www.revrobotics.com/content/docs/REV-11-1852-DR.pdf",
            47.6,
            111.1,
            4.8,
            4.7,
            38.1,
            101.6,
            4,
        ),
        Equipment(
            "Adafruit",
            "4296",
            "Raspberry Pi 4 Model B 4GB",
            12000,
            "https://www.adafruit.com/product/4296",
            "https://datasheets.raspberrypi.com/rpi4/raspberry-pi-4-mechanical-drawing.pdf",
            85,
            56,
            3.5,
            3.5,
            58,
            49,
            2.5,
        ),
    )
}


def parts_catalog():
    from .outfit_parts import sources
    from .swerve_stock import catalog

    return {
        "wcp_x2": catalog() | {"fitted": sources()},
        "scope": "Plate stock, WCP drivetrain and equipment patterns. Recheck price, fit and inventory.",
        "sheets": [s.record() for s in SHEETS],
        "blind_rivets": [item.record() for item in RIVETS.values()],
        "hardware": [item.record() for item in [*SCREWS.values(), WASHER, NUT]],
        "devices": [d.record() for d in DEVICES.values()],
    }
