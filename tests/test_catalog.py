import httpx
import pytest

from mccad.mcmaster import Link, cad_bytes, lookup


def test_subscribed_product():
    paths = []

    def vendor(req):
        assert req.url.host == "api.mcmaster.com" and req.method == "GET"
        paths.append(req.url.path)
        if req.url.path == "/v1/products/DEMO123":
            return httpx.Response(
                200,
                json={
                    "PartNumber": "DEMO123",
                    "ProductStatus": "Active",
                    "Specifications": [{"Attribute": "Width", "Values": ["4 mm"]}],
                    "Links": [{"Key": "STEP", "Value": "/v1/cad/example.step"}],
                },
            )
        if req.url.path == "/v1/cad/example.step":
            return httpx.Response(200, content=b"mock model")
        return httpx.Response(403, text="do not log this")

    with httpx.Client(transport=httpx.MockTransport(vendor)) as c:
        p = lookup(c, "DEMO123")
        assert p.Specifications[0].Values == ["4 mm"]
        assert cad_bytes(c, p, "STEP") == b"mock model"
        for bad in ["https://untrusted.invalid/x", "/v1/cad/../other", "/v1/cad/%2e%2e/secret"]:
            p.Links = [Link(Key="STEP", Value=bad)]
            with pytest.raises(ValueError):
                cad_bytes(c, p, "STEP")
        assert len(paths) == 2
        with pytest.raises(RuntimeError, match="^catalog status 403$"):
            lookup(c, "DEMO404")
