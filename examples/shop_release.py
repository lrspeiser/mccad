"""Build, diagnose and authorize an optical fixture packet in a disposable workspace."""

import argparse
import asyncio
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from examples.material_fixture import PROJECT, fixture
from examples.project_transfer import workspace
from mccad.release import approval_message


def native_fixture(thickness):
    source = fixture()
    graph = source["graph"]
    graph["features"]["base_blank"]["size"][2] = thickness
    graph["parts"]["riser"]["density_kg_m3"] = 2700
    for name in ("near_riser", "far_riser"):
        graph["occurrences"][name]["origin"][2] = thickness
    return source


def sheets():
    def part(name, size):
        return {
            "target": "part",
            "part": name,
            "checks": [
                {"axis": axis, "nominal_mm": mm, "tolerance_mm": 0.05}
                for axis, mm in zip("xyz", size, strict=True)
            ],
            "section": {"axis": "z", "at_mm": 3, "dxf": True},
        }

    return [{"target": "assembly"}, part("base", (110, 52, 6)), part("riser", (20, 18, 6))]


def machining():
    make = {"method": "make", "material": "6061_t6", "stock_sku": "am-5675", "process": "mill"}
    return {
        "base": make | {"blank_mm": [112, 54, 6.35]},
        "riser": make | {"blank_mm": [22, 20, 6.35]},
    }


async def replay(out, executable=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the demo")
    out.mkdir(parents=True, exist_ok=True)
    signer = Ed25519PrivateKey.generate()
    (out / "release-reviewers.json").write_text(
        json.dumps(
            {
                "fixture_demo": {
                    "public_key": signer.public_key().public_bytes_raw().hex(),
                    "projects": [PROJECT],
                    "profiles": ["mill_review"],
                }
            }
        )
    )
    async with workspace(out, str(executable) if executable else None) as call:

        async def candidate(thickness, base=None):
            draft = await call(
                "change_preview",
                {
                    "project": PROJECT,
                    "key": f"make-{thickness}mm",
                    "base": base,
                    "source": native_fixture(thickness),
                },
            )
            await call(
                "change_commit",
                {"project": PROJECT, "preview": draft["handle"], "revision": draft["revision"]},
            )
            pin = {"kind": "native", "project": PROJECT, "revision": draft["revision"]}
            drawings = await call("drawing_generate", {"source": pin, "sheets": sheets()})
            bom = await call("bom_generate", {"source": pin, "assignments": machining()})
            packet = await call(
                "fabrication_packet",
                {
                    "source": pin,
                    "profile": "mill_review",
                    "drawings": drawings["handle"],
                    "bom": bom["handle"],
                },
            )
            review = await call("release_preflight", {"handle": packet["handle"]})
            return draft, drawings, packet, review

        first, before_drawing, blocked, diagnostic = await candidate(5)
        assert not diagnostic["eligible"]
        assert any(
            row["target"] == "base" and row["id"] == "dimension_z_outside_tolerance"
            for row in diagnostic["issues"]
        )
        edited, after_drawing, fixed, ready = await candidate(6, first["revision"])
        assert ready["eligible"]
        exceptions = [
            row
            | {
                "note": "Review the geometry packet. Request a fresh supplier quote and stock confirmation before ordering."
            }
            for row in ready["challenge"]["required_exceptions"]
        ]
        approved = await call(
            "release_authorize",
            {
                "preflight": ready["handle"],
                "reviewer": "fixture_demo",
                "exceptions": exceptions,
                "signature": signer.sign(
                    approval_message(ready["challenge"], "fixture_demo", exceptions)
                ).hex(),
            },
        )
        released = await call("release_publish", {"handle": approved["handle"]})
        again = await call("release_publish", {"handle": approved["handle"]})
        assert released == again
        inventory = await call("artifact_manifest", {"handle": released["handle"]})
        assert inventory["revision"] == edited["revision"]
        assert any(row["name"] == "shop-release.zip" for row in inventory["files"])
        if executable:
            await call("desktop_present", {"handle": released["handle"]})
    trace = {
        "first": first,
        "before_drawing": before_drawing,
        "blocked": blocked,
        "diagnostic": diagnostic,
        "edited": edited,
        "after_drawing": after_drawing,
        "fixed": fixed,
        "ready": ready,
        "release": released,
        "approval": approved,
        "inventory": inventory,
    }
    for row in trace.values():
        row.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    options = parser.parse_args()
    data = asyncio.run(replay(options.workspace.resolve(), options.app_executable))
    print(data["release"]["shop_release"])
