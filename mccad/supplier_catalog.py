"""Resolve the local vendor references and bind selections in an exact change preview."""

from typing import Literal

from pydantic import Field

from .change import preview
from .joints import NUT, SCREWS, WASHER
from .project_intent import ProjectIntent
from .revisions import Branch, FeatureID, Key, Project, Read, Sha, Write, load
from .sourcing_inputs import PartSourcing, ProductKey, SupplierOffer, Vendor
from .stock import DEVICES, OBSERVED, SHEETS
from .swerve_stock import catalog as wcp
from .validation import Strict


class CatalogSearch(Strict):
    query: str = Field(default="", max_length=120)
    vendor: Vendor | None = None
    offset: int = Field(default=0, ge=0, le=4096)
    limit: int = Field(default=24, ge=1, le=100)


class CatalogOffer(ProductKey):
    source: Literal["local", "authorized_mcmaster"] = "local"


def catalog_offer(request: CatalogOffer):
    if request.source == "local":
        return catalog_part_get(request)
    if request.vendor != "mcmaster":
        raise ValueError("Select vendor mcmaster for the authorized McMaster-Carr source")
    from .mcmaster_catalog import offer_for

    return offer_for(request.sku)


class CatalogLock(Strict):
    project: Project
    branch: Branch = "main"
    base: Sha
    key: Key
    parts: dict[FeatureID, PartSourcing] = Field(min_length=1, max_length=64)


def local_offers():
    items = [
        SupplierOffer(
            vendor="gobilda",
            sku=entry.sku,
            item=entry.description,
            product_url=entry.record()["url"],
            pack_qty=25,
            pack_price_minor=entry.price_usd_cents,
            currency="USD",
            observed_on=OBSERVED,
            basis="catalog_reference",
            provenance="goBILDA catalog reference retained by Outpace",
        )
        for entry in [*SCREWS.values(), WASHER, NUT]
    ]
    items += [
        SupplierOffer(
            vendor="andymark",
            sku=sheet.sku,
            item=f"{sheet.material} {sheet.nominal_in} in sheet",
            product_url=sheet.url,
            pack_qty=1,
            pack_price_minor=sheet.price_usd_cents,
            currency="USD",
            observed_on=OBSERVED,
            basis="catalog_reference",
            provenance="AndyMark sheet catalog reference retained by Outpace",
        )
        for sheet in SHEETS
    ]
    vendors = {"REV Robotics": "rev", "Adafruit": "adafruit"}
    items += [
        SupplierOffer(
            vendor=vendors[device.vendor],
            sku=device.sku,
            item=device.description,
            product_url=device.url,
            pack_qty=1,
            pack_price_minor=device.price_usd_cents,
            currency="USD",
            observed_on=OBSERVED,
            basis="catalog_reference",
            provenance="Outpace equipment catalog reference",
        )
        for device in DEVICES.values()
    ]
    snapshot = wcp()
    items += [
        SupplierOffer(
            vendor="wcp",
            sku=entry["sku"],
            item=entry["item"],
            product_url=entry["order_url"],
            pack_qty=1,
            pack_price_minor=round(entry["unit_usd"] * 100),
            currency="USD",
            observed_on=snapshot["observed"],
            basis="catalog_reference",
            provenance="WestCoast Products catalog reference retained by Outpace",
        )
        for entry in snapshot["core"] + snapshot["tube_options"]
    ]
    return sorted(items, key=lambda item: item.key)


def catalog_search(request: CatalogSearch):
    terms = request.query.casefold().split()
    matches = [
        row
        for row in local_offers()
        if (request.vendor is None or request.vendor == row.vendor)
        and all(term in f"{row.vendor} {row.sku} {row.item}".casefold() for term in terms)
    ]
    end = request.offset + request.limit
    return {
        "offers": [row.model_dump() for row in matches[request.offset : end]],
        "matches": len(matches),
        "next_offset": end if end < len(matches) else None,
    }


def catalog_part_get(request: ProductKey):
    selected = next((offer for offer in local_offers() if offer.key == request.key), None)
    if selected is None:
        raise ValueError(
            "Supplier part is absent from local references. Supply an authorized offer snapshot."
        )
    record = {"offer": selected.model_dump()}
    sheet = next((item for item in SHEETS if item.sku.upper() == selected.sku.upper()), None)
    if selected.vendor == "andymark" and sheet:
        record["stock"] = sheet.record()
    device = next(
        (item for item in DEVICES.values() if item.sku.upper() == selected.sku.upper()), None
    )
    if selected.vendor in {"rev", "adafruit"} and device:
        record["interface"] = device.record()
    return record


def catalog_lock_request(request: CatalogLock):
    record = load(Read(project=request.project, branch=request.branch, revision=request.base))
    plan = record["plan"]
    metadata = ProjectIntent.model_validate(record.get("metadata", {})).model_dump()
    procurement = metadata.get("procurement") or {"parts": {}, "extras": []}
    for part, assignment in request.parts.items():
        geometry = plan["fingerprints"].get(f"part.{part}")
        if not geometry:
            raise ValueError(f"Unknown part definition: {part}")
        procurement["parts"][part] = assignment.model_dump() | {"geometry_fingerprint": geometry}
    metadata["procurement"] = procurement
    return Write(
        project=request.project,
        branch=request.branch,
        base=request.base,
        key=request.key,
        metadata=ProjectIntent.model_validate(metadata),
    )


def catalog_lock(request: CatalogLock):
    return preview(catalog_lock_request(request))
