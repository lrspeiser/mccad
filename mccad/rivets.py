"""Small traceable catalog of open-end, domed aluminum POP blind rivets.

Keep the original inch dimensions. The metric grip boundaries printed beside
them are rounded too coarsely for testing tolerance stacks at a transition.
"""

from dataclasses import asdict, dataclass
from math import ceil

SOURCE = "https://www.stanleyengineeredfastening.com/-/media/Web/SEF/Resources/Docs/POP/POP-Rivet-Catalog.pdf#page=14"
INCH = 25.4


@dataclass(frozen=True)
class Series:
    diameter_in: float
    hole_in: tuple[float, float]
    body_in: tuple[float, float]
    flange_max_in: float
    head_max_in: float
    shear_n: int
    tensile_n: int


@dataclass(frozen=True)
class Rivet:
    sku: str
    series: Series
    grip_in: tuple[float, float]
    length_in: float
    protrusion_in: float

    @property
    def drill_mm(self):
        return round(sum(self.series.hole_in) * INCH * 250) / 500

    @property
    def head_mm(self):
        return ceil(self.series.head_max_in * INCH * 1000) / 1000

    @property
    def flange_mm(self):
        return ceil(self.series.flange_max_in * INCH * 500) / 500

    @property
    def body_mm(self):
        return ceil(self.series.body_in[1] * INCH * 500) / 500

    @property
    def reach_mm(self):
        return ceil(self.protrusion_in * INCH * 1000) / 1000

    def record(self):
        return asdict(self) | {
            "manufacturer": "Stanley Engineered Fastening",
            "family": "POP open end, 5052 aluminum body, aluminum mandrel, dome head",
            "source": SOURCE,
            "vendor": "Olander",
            "url": "https://www.olander.com/items/" + self.sku,
            "observed": "2026-12-12",
            "unit": "each",
            "price_usd_cents": None,
            "status": "Catalog strengths for screening only. Confirm lot, installation, lead time and quote.",
            "drill_mm": self.drill_mm,
            "grip_mm": [round(x * INCH, 6) for x in self.grip_in],
            "envelope_mm": {
                "shaft": self.body_mm,
                "head_diameter": self.flange_mm,
                "head_height": self.head_mm,
                "reach_before_setting": self.reach_mm,
            },
        }


SERIES = {
    3: Series(3 / 32, (0.097, 0.100), (0.092, 0.096), 0.198, 0.032, 378, 600),
    4: Series(1 / 8, (0.129, 0.133), (0.122, 0.128), 0.262, 0.040, 689, 1045),
    5: Series(5 / 32, (0.160, 0.164), (0.153, 0.159), 0.328, 0.047, 1000, 1556),
    6: Series(3 / 16, (0.192, 0.196), (0.183, 0.191), 0.393, 0.055, 1401, 2224),
}
RIVETS = {
    f"AD{code}ABS": Rivet(f"AD{code}ABS", SERIES[code // 10], (low, high), length, reach)
    for code, low, high, length, reach in [
        (34, 0.126, 0.250, 0.350, 0.450),
        (36, 0.251, 0.375, 0.475, 0.575),
        (43, 0.126, 0.187, 0.313, 0.433),
        (44, 0.188, 0.250, 0.375, 0.495),
        (45, 0.251, 0.312, 0.438, 0.558),
        (53, 0.126, 0.187, 0.338, 0.478),
        (54, 0.188, 0.250, 0.400, 0.540),
        (56, 0.251, 0.375, 0.525, 0.665),
        (64, 0.126, 0.250, 0.425, 0.585),
        (66, 0.251, 0.375, 0.550, 0.710),
    ]
}
