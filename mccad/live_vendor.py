"""Resolve vendor prices only for exact SKU matches on supported public storefronts."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx

from .sourcing_inputs import ProductKey

WCP = "https://wcproducts.com/products/"
MAX_RESPONSE = 2 * 1024 * 1024


def wcp_offer(sku):
    key = ProductKey(vendor="wcp", sku=sku)
    if not re.fullmatch(r"(?:WCP|KIT|BND)-[0-9]+", key.sku, re.IGNORECASE):
        return {"basis": "unavailable"}
    product = WCP + key.sku.lower()
    try:
        with httpx.stream("GET", product + ".js", timeout=6, follow_redirects=False) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > MAX_RESPONSE:
                    raise ValueError("Supplier response too large")
        published = json.loads(data)
        exact = [
            row
            for row in published["variants"]
            if (row.get("sku") or "").upper() == key.sku.upper()
        ]
        if len(exact) != 1:
            raise ValueError("Exact SKU variant unavailable")
        variant = exact[0]
        cents, variant_id = variant["price"], variant["id"]
        if type(cents) is not int or not 0 <= cents <= 1_000_000_000 or type(variant_id) is not int:
            raise ValueError("Invalid vendor price or variant")
        return {
            "basis": "vendor_storefront",
            "currency": "USD",
            "unit_minor": cents,
            "product_url": f"{product}?variant={variant_id}",
            "available": variant.get("available"),
            "observed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return {"basis": "unavailable", "product_url": product}


def live_prices(keys):
    """Each unique supported SKU is looked up only once per requested estimate."""
    if not keys:
        return {}
    with ThreadPoolExecutor(max_workers=min(6, len(keys))) as pool:
        return dict(zip(keys, pool.map(wcp_offer, keys), strict=True))
