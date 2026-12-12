"""Private, read-only product lookup for an already approved integration.

Never imported by the public study server. Caller supplies a client-certificate
context and a valid bearer token. No order or subscription operations.
"""

import re
import ssl
from contextlib import contextmanager

import httpx
from pydantic import BaseModel, ConfigDict, Field

BASE = "https://api.mcmaster.com/v1"


class Spec(BaseModel):
    Attribute: str
    Values: list[str]


class Link(BaseModel):
    Key: str
    Value: str


class Product(BaseModel):
    model_config = ConfigDict(extra="ignore")
    PartNumber: str
    ProductStatus: str
    Specifications: list[Spec] = Field(default_factory=list)
    Links: list[Link] = Field(default_factory=list)


@contextmanager
def connection(context: ssl.SSLContext, token: str):
    """Use a verified client certificate context from the private credential broker."""
    if not token or not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("verified TLS and an active token required")
    with httpx.Client(
        verify=context,
        headers={"Authorization": "Bearer " + token},
        follow_redirects=False,
        trust_env=False,
        timeout=20,
    ) as client:
        yield client


def _fetch(client: httpx.Client, path: str, limit: int):
    with client.stream("GET", BASE + path) as response:
        if response.status_code != 200:
            # Some vendor error payloads echo credentials. Never propagate response bodies.
            raise RuntimeError(f"catalog status {response.status_code}")
        result = bytearray()
        for chunk in response.iter_bytes():
            if len(result) + len(chunk) > limit:
                raise ValueError("catalog response exceeds limit")
            result.extend(chunk)
    return bytes(result)


def lookup(client: httpx.Client, part_number: str) -> Product:
    """Narrow SKU grammar for the pilot. Only query known subscribed products."""
    if not re.fullmatch(r"[A-Z0-9]{3,32}", part_number):
        raise ValueError("unsupported part number")
    product = Product.model_validate_json(_fetch(client, f"/products/{part_number}", 2_000_000))
    if product.PartNumber != part_number:
        raise ValueError("unexpected part number")
    return product


def cad_bytes(client: httpx.Client, product: Product, format_key: str) -> bytes:
    """Get a vendor-listed model into quarantine. Never follow arbitrary URLs."""
    if product.ProductStatus != "Active":
        raise ValueError("inactive item")
    links = [link.Value for link in product.Links if link.Key == format_key]
    if (
        len(links) != 1
        or not re.fullmatch(r"/v1/cad/[a-zA-Z0-9_./()+, -]+(?:%20[a-zA-Z0-9_./()+, -]*)*", links[0])
        or ".." in links[0]
    ):
        raise ValueError("unsupported, ambiguous or missing CAD link")
    return _fetch(client, links[0][3:], 64_000_000)
