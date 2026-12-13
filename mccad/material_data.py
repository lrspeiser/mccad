"""Versioned material data carried by the accepted CAD revision."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .validation import Strict

MaterialID = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_]{0,47}$")]
Form = Literal["sheet", "plate", "bar", "tube", "other"]
Process = Literal["machining", "sheet_cutting", "forming", "other"]
MassLimit = Annotated[float, Field(gt=0, le=1e9)]


class Material(Strict):
    id: MaterialID
    version: str = Field(min_length=1, max_length=48)
    name: str = Field(min_length=1, max_length=100)
    forms: list[Form] = Field(min_length=1, max_length=5)
    processes: list[Process] = Field(min_length=1, max_length=4)
    density_kg_m3: float = Field(ge=0.001, le=100_000)
    density_tolerance_pct: float | None = Field(default=None, ge=0, le=30)
    young_mpa: float | None = Field(default=None, gt=0, le=10_000_000)
    poisson: float | None = Field(default=None, ge=0, le=0.45)
    source: str = Field(min_length=1, max_length=300)
    url: str | None = Field(default=None, max_length=400, pattern=r"^https://[^\s]+$")
    basis: Literal["manufacturer_nominal", "certificate", "user_estimate"]


class StockReference(Strict):
    sku: str = Field(min_length=1, max_length=100)
    material: MaterialID
    thickness_mm: float = Field(gt=0, le=5000)
    url: str = Field(max_length=400, pattern=r"^https://[^\s]+$")
    observed: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class MaterialLock(Strict):
    material: Material
    stock: StockReference | None = None
    finish: str | None = Field(default=None, min_length=1, max_length=100)
    process: Process | None = None

    @model_validator(mode="after")
    def matches(self):
        if self.stock and self.stock.material != self.material.id:
            raise ValueError("Stock grade differs from the locked material")
        if self.process and self.process not in self.material.processes:
            raise ValueError("The specified process is outside the material reference scope")
        return self


class MaterialPlan(Strict):
    parts: dict[MaterialID, MaterialLock] = Field(default_factory=dict, max_length=256)
    max_mass_g: MassLimit | None = None


ALUMINUM = Material(
    id="6061_t6",
    version="tk-2018-06",
    name="6061-T6 aluminum",
    forms=["sheet", "plate"],
    processes=["machining", "sheet_cutting"],
    density_kg_m3=2700,
    young_mpa=70000,
    poisson=70000 / (2 * 26300) - 1,
    source="thyssenkrupp EN AW-6061, MX/TIS_06.2018, p. 4. Poisson ratio derived from E and G.",
    url="https://ucpcdn.thyssenkrupp.com/_legacy/UCPthyssenkruppBAMXUK/assets.files/material-data-sheets/aluminium/aluminium-6061.pdf#page=4",
    basis="manufacturer_nominal",
)
STAINLESS = Material(
    id="304_stainless",
    version="outokumpu-core-table-7",
    name="304 stainless steel",
    forms=["sheet", "plate"],
    processes=["machining", "sheet_cutting", "forming"],
    density_kg_m3=7900,
    young_mpa=200000,
    source="Outokumpu Core range datasheet, Core 304/4301, table 7 at 20 °C.",
    url="https://otke-cdn.outokumpu.com/-/media/files/products/core/outokumpu-core-range-datasheet.pdf?modified=20221122121748&revision=f7b9e135-3cda-4a66-a99c-cf9de462e819#page=10",
    basis="manufacturer_nominal",
)
MATERIALS = {row.id: row for row in (ALUMINUM, STAINLESS)}
