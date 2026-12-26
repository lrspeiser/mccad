"""Review a fixture with checked STEP, solved loads and labeled sample gauge data."""

import argparse
import asyncio
import base64
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from examples.project_transfer import workspace
from examples.shop_release import PROJECT, machining, native_fixture, sheets
from examples.viewer_review import compact
from mccad.release import approval_message

REVIEWER = "fixture_demo"
PART = {"kind": "part", "id": "base"}
OCCURRENCE = {"kind": "occurrence", "id": "base"}


def base_requirement():
    return {
        "description": "Base plate stock thickness at the inspection section",
        "comparison": "equal",
        "target": {"value": 6, "unit": "mm"},
        "tolerance": {"value": 0.05, "unit": "mm"},
        "priority": "required",
    }


def fixture_load(source):
    return {
        "source": source,
        "occurrence": "base",
        "material": {
            "name": "Aluminum benchmark",
            "young_mpa": 69000,
            "poisson": 0.33,
            "density_kg_m3": 2700,
            "basis": "Nominal linear elastic properties for the demonstration fixture.",
        },
        "regions": {
            "clamp": {"point_mm": [0, 26, 3], "outward": [-1, 0, 0]},
            "tool_load": {"point_mm": [110, 26, 3], "outward": [1, 0, 0]},
        },
        "supports": [{"region": "clamp"}],
        "loads": [
            {
                "id": "fixture_load",
                "actions": [{"kind": "force", "region": "tool_load", "vector_n": [0, 0, -10]}],
                "max_displacement_mm": 0.3,
            },
        ],
        "mesh": {"coarse_mm": 6, "fine_mm": 3.5},
        "display_scale": 24,
    }


def synthetic_reading(upload):
    return {
        "kind": "physical_measurement",
        "requirement": "base_thickness",
        "origin": "synthetic",
        "observed_on": "2026-12-13",
        "specimen": "Software test fixture",
        "operator": "Outpace replay generator",
        "instrument": "Virtual gauge",
        "calibration": "Synthetic demo setting",
        "procedure": "Generated gauge row for software tests.",
        "reading": {"value": 6, "unit": "mm"},
        "uncertainty": 0.02,
        "uncertainty_basis": "Illustrative expanded interval for the software fixture",
        "attachments": [upload | {"label": "Synthetic gauge record", "extension": "csv"}],
    }


async def replay(out, executable=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace")
    out.mkdir(parents=True, exist_ok=True)
    signer = Ed25519PrivateKey.generate()
    (out / "release-reviewers.json").write_text(
        json.dumps(
            {
                REVIEWER: {
                    "public_key": signer.public_key().public_bytes_raw().hex(),
                    "projects": [PROJECT],
                    "profiles": ["mill_review"],
                }
            }
        )
    )
    async with workspace(out, executable) as call:
        model = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "fixture-evidence",
                "source": native_fixture(6),
                "metadata": {"requirements": {"base_thickness": base_requirement()}},
            },
        )
        accepted = await call(
            "change_commit",
            {"project": PROJECT, "revision": model["revision"], "preview": model["handle"]},
        )
        pin = {"kind": "native", "project": PROJECT, "revision": accepted["revision"]}
        drawings = await call("drawing_generate", {"source": pin, "sheets": sheets()})
        bom = await call("bom_generate", {"source": pin, "assignments": machining()})
        analysis_plan = await call("analysis_case_plan", fixture_load(pin))
        solved = await call("analysis_run", {"plan": analysis_plan["handle"]})
        assert solved["structural"]["status"] == "within_limits"
        case = await call("analysis_result", {"handle": solved["handle"], "load": "fixture_load"})

        async def attach(title, scope, record):
            return await call(
                "evidence_add", {"source": pin, "title": title, "scope": scope, "record": record}
            )

        inspection = await attach(
            "Base STEP thickness",
            PART,
            {"kind": "inspection", "drawing": drawings["handle"], "sheet": 2, "axis": "z"},
        )
        simulation = await attach(
            "Base under a 10 N fixture load",
            OCCURRENCE,
            {"kind": "simulation", "analysis": "structural", "result": solved["handle"]},
        )
        virtual_csv = (
            b"specimen,reading_mm,uncertainty_mm,source\nsoftware-fixture,6.00,0.02,synthetic\n"
        )
        upload = {
            "format": "evidence",
            "size": len(virtual_csv),
            "sha256": hashlib.sha256(virtual_csv).hexdigest(),
        }
        uploaded = await call(
            "artifact_register", upload | {"data_base64": base64.b64encode(virtual_csv).decode()}
        )
        assert uploaded["complete"]
        sample = await attach("Synthetic gauge record", PART, synthetic_reading(upload))
        assert sample["record"]["assessment"]["numeric_result"] == "within_limits"
        assert sample["record"]["assessment"]["status"] == "synthetic"
        claims = [
            {
                "id": name,
                "scope": evidence["record"]["scope"],
                "selector": evidence["record"]["selector"],
            }
            for name, evidence in (
                ("step_span", inspection),
                ("fixture_load", simulation),
                ("bench_gauge", sample),
            )
        ]
        parameters = {
            "source": pin,
            "profile": "mill_review",
            "drawings": drawings["handle"],
            "bom": bom["handle"],
            "evidence_records": [e["handle"] for e in (inspection, simulation, sample)],
        }

        async def packet(needed):
            assembled = await call("fabrication_packet", parameters | {"required_records": needed})
            return assembled, await call("release_preflight", {"handle": assembled["handle"]})

        blocked, physical = await packet(claims)
        assert not physical["eligible"]
        assert [row["satisfied"] for row in physical["evidence_claims"]] == [True, True, False]
        ready_packet, review = await packet(claims[:2])
        assert review["eligible"] and len(review["challenge"]["evidence_set_sha256"]) == 64
        exceptions = [
            row
            | {"note": "The demo covers document review. Verify supplier terms before purchasing."}
            for row in review["challenge"]["required_exceptions"]
        ]
        approved = await call(
            "release_authorize",
            {
                "preflight": review["handle"],
                "reviewer": REVIEWER,
                "exceptions": exceptions,
                "signature": signer.sign(
                    approval_message(review["challenge"], REVIEWER, exceptions)
                ).hex(),
            },
        )
        release = await call("release_publish", {"handle": approved["handle"]})
        reopened = await call(
            "evidence_read", {"handle": release["handle"], "record_id": simulation["record"]["id"]}
        )
        assert reopened["record"] == simulation["record"]
        assert len(reopened["claims"]) == 2 and len(reopened["records"]) == 3
        if executable:
            await call("desktop_present", {"handle": release["handle"]})
    trace = {
        key: compact(value)
        for key, value in {
            "model": model,
            "drawings": drawings,
            "bom": bom,
            "solver": solved,
            "inspection": inspection,
            "simulation": simulation,
            "sample": sample,
            "blocked_packet": blocked,
            "blocked_review": physical,
            "shop_packet": ready_packet,
            "preflight": review,
            "approval": approved,
            "release": release,
        }.items()
    } | {"readback": reopened, "load_case": case["loads"][0]}
    (out / "evidence-trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    release_dir = out / "v2" / release["run"]
    (out / "fixture-evidence-release.zip").write_bytes(
        (release_dir / "shop-release.zip").read_bytes()
    )
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app")
    args = parser.parse_args()
    result = asyncio.run(replay(args.workspace.resolve(), args.app))
    print(result["release"]["shop_release"])
