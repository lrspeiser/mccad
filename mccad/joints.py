"""M4 fastener stack with explicit grip, underside clearance, mass and pack accounting."""

from dataclasses import asdict, dataclass
from math import ceil, pi, sqrt

SUPPLIER = "https://www.gobilda.com/"
EAR_MM = 3
WASHER_MM = 1
NUT_MM = 2.75
PITCH_MM = 0.7
HEAD_SEAT = EAR_MM + WASHER_MM
HEAD_MM = 4
NUT_FLATS = 7


@dataclass(frozen=True)
class Item:
    sku: str
    description: str
    price_usd_cents: int
    mass_g: float
    slug: str
    step_sha256: str

    def record(self):
        return asdict(self) | {
            "url": SUPPLIER + self.slug + "/",
            "step_archive": SUPPLIER + "content/step_files/" + self.sku + ".zip",
            "vendor": "goBILDA",
            "observed": "2026-12-12",
            "unit": "pack of 25",
            "status": "reference only, check dimensions, availability and price",
        }

    def order(self, count):
        packs = ceil(count / 25)
        return self.record() | {
            "quantity": packs,
            "pieces_needed": count,
            "pieces_extra": packs * 25 - count,
            "subtotal_usd_cents": packs * self.price_usd_cents,
        }


NUT = Item(
    "2811-0004-0007",
    "M4 x 0.7 hex nut",
    249,
    0.69,
    "2811-series-zinc-plated-steel-hex-nut-m4-x-0-7mm-7mm-hex-25-pack",
    "24225d869073b11bd0d6bf52606b995778fa91aba6092665ad723190f3f26535",
)
WASHER = Item(
    "2801-0004-0008",
    "4 x 8 mm washer",
    199,
    0.29,
    "2801-series-zinc-plated-steel-washer-4mm-id-x-8mm-od",
    "f8768b58694baf8ce9a72dd4ed1bb57e1741c8633afd8331cd8721b16962e43a",
)
SCREWS = {
    length: Item(
        f"2800-0004-{length:04d}",
        f"M4 x 0.7 socket head screw {length} mm",
        cents,
        grams,
        f"m4-x-0-7mm-zinc-plated-socket-head-screw-{length}mm-length",
        checksum,
    )
    for length, cents, grams, checksum in (
        (10, 339, 1.8, "a5e23f8f27d35395fd0c162f64a8dc4d4377c077081d0a77c71c771afd1da4d6"),
        (12, 359, 2.0, "f0088b3f9a17994513570c4f8aa770d58ba945aabec4fa72864f27db9c04dee7"),
        (14, 369, 2.1, "6b8513058c6edcae4a2eb988d3fdce45c8b25595b7afba44d4ecc9c63b385d4f"),
        (16, 379, 2.3, "bf2c2c9ef1744bf8fce887401d85ad5a6271f9a1f799ca96480be90ef8f6f102"),
    )
}


def joint(length, sheet_mm, allowance_mm):
    item = SCREWS[length]
    below = length - HEAD_SEAT - sheet_mm
    return {
        "length_mm": length,
        "upper_seat_mm": HEAD_SEAT,
        "sheet_mm": sheet_mm,
        "grip_mm": HEAD_SEAT + sheet_mm + WASHER_MM,
        "nut_height_mm": NUT_MM,
        "min_tail_mm": round(below - WASHER_MM - NUT_MM - allowance_mm, 6),
        "max_underside_mm": round(max(below, WASHER_MM + NUT_MM) + allowance_mm, 6),
        "mass_g": item.mass_g + 2 * WASHER.mass_g + NUT.mass_g,
        "screw_sku": item.sku,
        "washer_sku": WASHER.sku,
        "nut_sku": NUT.sku,
    }


def orders(length, count):
    return [SCREWS[length].order(count), WASHER.order(2 * count), NUT.order(count)]


def add_hardware(graph, length, *, with_nut=True):
    """Smooth mating cylinders represent threads. Effective density preserves catalog mass."""
    f = graph["features"]

    def cylinder(name, r, z, h):
        f[name] = {"op": "cylinder", "origin": [0, 0, z], "height": h, "radius": r}

    def hexagon(name, flats, z, h):
        f[name] = {
            "op": "regular_prism",
            "sides": 6,
            "origin": [0, 0, z],
            "height": h,
            "across_flats": flats,
        }

    def cut(name, stock, tool):
        f[name] = {"op": "cut", "stock": stock, "tool": tool}

    def define(part, volume, item):
        graph["parts"][part] = {"body": part, "density_kg_m3": item.mass_g * 1e6 / volume}

    cylinder("m4_shank", 2, -length, length)
    cylinder("m4_cap", 3.5, 0, HEAD_MM)
    f["m4_blank"] = {"op": "fuse", "left": "m4_shank", "right": "m4_cap"}
    hexagon("m4_socket", 3, 2, 3)
    cut("m4_screw", "m4_blank", "m4_socket")
    define("m4_screw", pi * (length * 4 + HEAD_MM * 3.5**2) - sqrt(3) * 3**2, SCREWS[length])
    cylinder("m4_clear", 2, -1, 5)
    if with_nut:
        hexagon("nut_blank", NUT_FLATS, 0, NUT_MM)
        cut("m4_nut", "nut_blank", "m4_clear")
        define("m4_nut", (sqrt(3) * NUT_FLATS**2 / 2 - 4 * pi) * NUT_MM, NUT)
    cylinder("washer_blank", 4, 0, WASHER_MM)
    cut("m4_washer", "washer_blank", "m4_clear")
    define("m4_washer", 12 * pi * WASHER_MM, WASHER)


def place_joint(graph, parent, index, xy, sheet_mm):
    name = f"{parent}_joint_{index}"
    graph["frames"][name] = {"parent": parent, "origin": [*xy, 0]}
    for label, part, z in (
        ("bolt", "m4_screw", HEAD_SEAT),
        ("upper", "m4_washer", EAR_MM),
        ("lower", "m4_washer", -sheet_mm - WASHER_MM),
        ("nut", "m4_nut", -sheet_mm - WASHER_MM - NUT_MM),
    ):
        graph["occurrences"][f"{name}_{label}"] = {"frame": name, "part": part, "origin": [0, 0, z]}
