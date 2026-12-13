"""Data-only sourcing records retained with CAD project history and signed bills."""

from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, Field, model_validator

from .validation import Strict

SourcingKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
PartRef = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]{1,200}$")]
RefHash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Vendor = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{1,47}$")]
SKU = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,79}$")]
Short = Annotated[str, Field(min_length=1, max_length=160)]
Description = Annotated[str, Field(min_length=1, max_length=320)]
Currency = Literal["USD", "CAD", "EUR", "GBP"]


def dated(value):
    date.fromisoformat(value)
    return value


def public_url(value):
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Supply an HTTPS product or source URL without embedded credentials")
    return value


OfferDate = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$"), AfterValidator(dated)]
OfferURL = Annotated[str, Field(max_length=800), AfterValidator(public_url)]


class ProductKey(Strict):
    vendor: Vendor
    sku: SKU

    @property
    def key(self):
        return self.vendor, self.sku.upper()


class SupplierOffer(ProductKey):
    item: Short
    product_url: OfferURL
    pack_qty: int | None = Field(default=None, ge=1, le=1_000_000)
    pack_price_minor: int | None = Field(default=None, ge=0, le=1_000_000_000)
    currency: Currency | None = None
    minimum_packs: int = Field(default=1, ge=1, le=1_000_000)
    pack_multiple: int = Field(default=1, ge=1, le=1_000_000)
    available_packs: int | None = Field(default=None, ge=0, le=1_000_000_000)
    lead_days: int | None = Field(default=None, ge=0, le=2000)
    observed_on: OfferDate
    expires_on: OfferDate | None = None
    basis: Literal["catalog_reference", "supplier_quote", "vendor_api", "user_snapshot"]
    provenance: Description
    rev: Short | None = None
    geometry_sha256: RefHash | None = None

    @model_validator(mode="after")
    def prices_and_dates(self):
        if self.pack_price_minor is not None and (self.pack_qty is None or self.currency is None):
            raise ValueError("A pack price needs a known number of pieces and a currency")
        if self.available_packs is not None and self.pack_qty is None:
            raise ValueError("Pack availability needs a known pack quantity")
        if self.expires_on and self.expires_on < self.observed_on:
            raise ValueError("Offer expiry precedes observation")
        return self


class EquivalentOffer(Strict):
    offer: SupplierOffer
    disposition: Literal["candidate", "reviewed"]
    interface_basis: Description


class BuyPart(Strict):
    method: Literal["buy"]
    offer: SupplierOffer
    alternates: list[EquivalentOffer] = Field(default_factory=list, max_length=6)
    review_basis: Description
    geometry_fingerprint: RefHash | None = None

    @model_validator(mode="after")
    def distinct_alternates(self):
        keys = {entry.offer.key for entry in self.alternates}
        if self.offer.key in keys or len(keys) != len(self.alternates):
            raise ValueError("Specify distinct alternative supplier parts")
        return self


class MakePart(Strict):
    method: Literal["make"]
    material: Short
    process: Literal["router", "mill", "lathe", "sheet", "print", "other"]
    stock_sku: SKU | None = None
    blank_mm: list[Annotated[float, Field(gt=0, le=10000)]] | None = Field(
        default=None, min_length=3, max_length=3
    )
    finish: Short | None = None
    geometry_fingerprint: RefHash | None = None

    @model_validator(mode="after")
    def stock_needs_dimensions(self):
        if self.stock_sku and self.blank_mm is None:
            raise ValueError("Specify the machining blank dimensions when assigning a stock sheet")
        return self


class StockPart(Strict):
    method: Literal["stock"]
    stockroom_id: Short
    geometry_fingerprint: RefHash | None = None


PartSourcing = Annotated[BuyPart | MakePart | StockPart, Field(discriminator="method")]


class ConsumedItem(Strict):
    id: SourcingKey
    offer: SupplierOffer
    quantity_per_unit: int = Field(ge=1, le=100000)
    note: Description


class Procurement(Strict):
    parts: dict[SourcingKey, PartSourcing] = Field(default_factory=dict, max_length=64)
    extras: list[ConsumedItem] = Field(default_factory=list, max_length=48)

    @model_validator(mode="after")
    def extra_ids(self):
        if len({extra.id for extra in self.extras}) != len(self.extras):
            raise ValueError("Use distinct IDs for unmodeled purchasing lines")
        return self
