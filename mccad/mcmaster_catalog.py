"""Read opted-in McMaster-Carr product information for an already subscribed SKU."""

import json
import os
import re
import ssl
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from .sourcing_inputs import SupplierOffer

DOCS = "https://www.mcmaster.com/help/api"
BASE = "https://api.mcmaster.com/v1"


def fetch(client, path):
    try:
        with client.stream("GET", BASE + path) as response:
            if response.status_code == 403:
                raise RuntimeError("McMaster-Carr rejected the session or product subscription")
            if response.status_code != 200:
                raise RuntimeError(f"McMaster-Carr returned HTTP {response.status_code}")
            data = bytearray()
            for chunk in response.iter_bytes():
                if len(data) + len(chunk) > 256 * 1024:
                    raise RuntimeError("McMaster-Carr response exceeded 256 KiB")
                data.extend(chunk)
        return json.loads(data, parse_float=Decimal)
    except (httpx.HTTPError, ValueError) as error:
        raise RuntimeError("McMaster-Carr product information could not be read") from error


def normalize(sku, product, tiers, observed, currency):
    if not isinstance(product, dict) or product.get("PartNumber", "").upper() != sku:
        raise RuntimeError("McMaster-Carr response identified a different product")
    if not isinstance(tiers, list):
        raise RuntimeError("McMaster-Carr response did not contain price tiers")  # noqa: TRY004
    active = str(product.get("ProductStatus", "")).casefold() == "active"
    lowest = None
    prices = []
    for row in tiers:
        amount = row.get("Amount") if isinstance(row, dict) else None
        quantity = row.get("MinimumQuantity") if isinstance(row, dict) else None
        unit = row.get("UnitOfMeasure") if isinstance(row, dict) else None
        if (
            not isinstance(amount, (int, Decimal))
            or isinstance(amount, bool)
            or not isinstance(quantity, int)
            or isinstance(quantity, bool)
            or quantity < 1
            or not isinstance(unit, str)
        ):
            continue
        amount = Decimal(amount)
        minor = amount * 100
        if not amount.is_finite() or not (0 <= minor <= 1_000_000_000):
            continue
        if (
            quantity == 1
            and unit.casefold().strip() == "each"
            and minor == minor.to_integral_value()
        ):
            lowest = int(minor) if lowest is None else min(lowest, int(minor))
        prices.append({"amount": str(amount), "minimum_quantity": quantity, "unit": unit})
    detail = product.get("DetailDescription") or product.get("FamilyDescription") or sku
    if active:
        offer = SupplierOffer(
            vendor="mcmaster",
            sku=sku,
            item=str(detail)[:160],
            product_url="https://www.mcmaster.com/" + sku + "/",
            pack_qty=1 if lowest is not None else None,
            currency=currency,
            pack_price_minor=lowest if currency else None,
            observed_on=observed,
            basis="vendor_api",
            provenance="McMaster-Carr authorized Product Information API",
        )
    else:
        offer = None
    return {
        "offer": offer.model_dump() if offer else None,
        "status": product.get("ProductStatus"),
        "product_url": "https://www.mcmaster.com/" + sku + "/",
        "price_tiers": prices,
        "catalog_source": DOCS,
    }


def offer_for(part):
    sku = part.upper()
    if not re.fullmatch(r"[A-Z0-9]{5,34}", sku):
        raise ValueError("Use a McMaster-Carr alphanumeric part number")
    token = os.getenv("MCCAD_MCMASTER_TOKEN")
    cert = os.getenv("MCCAD_MCMASTER_CERT")
    if not token or not cert:
        raise RuntimeError("Authorized McMaster-Carr certificate and session are required")
    if os.getenv("MCCAD_PROJECTS") is not None:
        raise RuntimeError("This service has no per-project McMaster-Carr credential configuration")
    currency = os.getenv("MCCAD_MCMASTER_CURRENCY") or None
    if currency and currency not in {"USD", "CAD", "EUR", "GBP"}:
        raise ValueError("The configured McMaster-Carr currency is unsupported")
    tls = ssl.create_default_context()
    try:
        tls.load_cert_chain(
            cert,
            os.getenv("MCCAD_MCMASTER_CERT_KEY"),
            password=os.getenv("MCCAD_MCMASTER_CERT_PASSWORD") or "",
        )
    except (OSError, ssl.SSLError) as error:
        raise RuntimeError("McMaster-Carr client certificate could not be loaded") from error
    with httpx.Client(
        verify=tls,
        timeout=15,
        trust_env=False,
        follow_redirects=False,
        headers={"Authorization": f"Bearer {token}"},
    ) as client:
        route = f"/products/{sku}"
        product = fetch(client, route)
        if (
            isinstance(product, dict)
            and str(product.get("ProductStatus", "")).casefold() == "active"
        ):
            tiers = fetch(client, route + "/price")
        else:
            tiers = []
    return normalize(sku, product, tiers, datetime.now(UTC).date().isoformat(), currency)
