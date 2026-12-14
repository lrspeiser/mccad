"""Exercise drawing, stock, tolerance, reference and revision checks on the CAD suite."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import mkdtemp
from uuid import uuid4

from examples.mechanical_gate import accept, dimension, inspect, preview
from examples.metrology_review import replay as replay_references
from examples.project_transfer import workspace

SECTIONS = {
    "instrument-enclosure": ("base", 1),
    "round-display-mount": ("deck", 10),
    "panel-display-mount": ("deck", 10),
    "probe-fixture": ("base", 3),
}


async def check_stock(call, pin, drawings):
    stock = {
        name: {"method": "stock", "stockroom_id": f"qualification-{name}"}
        for name in ("seat", "guide", "tube", "tab")
    }
    purchase = stock | {
        "base": {
            "method": "make",
            "process": "mill",
            "material": "6061_t6",
            "stock_sku": "am-5675",
            "blank_mm": [82, 54, 9.525],
        }
    }

    async def preflight(assignments):
        bom = await call("bom_generate", {"source": pin, "assignments": assignments})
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
        return bom, packet, review

    _, _, blocked = await preflight(purchase)
    listed = await call("issue_list", {"handle": blocked["handle"]})
    stock_issue = next(
        row for row in listed["issues"] if row["code"] == "bom_stock_material_or_thickness_mismatch"
    )
    if blocked["eligible"] or stock_issue["occurrences"] != ["base"]:
        raise ValueError("The thin stock assignment should block the base packet")
    # Use a dimensioned shop blank for the base and keep the other stockroom checks open.
    purchase["base"].pop("stock_sku")
    bom, packet, ready = await preflight(purchase)
    blockers = {(row["id"], row["target"]) for row in ready["issues"]}
    expected = {("bom_confirm_stockroom_quantity", name) for name in stock}
    if ready["eligible"] or blockers != expected:
        raise ValueError(
            f"The base stock correction must preserve the separate stockroom checks: {ready['issues']}"
        )
    return stock_issue, [await inspect(call, result) for result in (bom, packet, ready)]


async def check_tolerance(call, pin):
    geometry = await call("geometry_query", {"source": pin, "kind": "occurrence"})
    rows = {entry["reference"]["occurrence"]: entry["reference"] for entry in geometry["items"]}
    evidence = {
        "kind": "drawing",
        "record": "Mechanical gate test limits for probe-guide diameters",
    }
    result = await call(
        "tolerance_evaluate",
        {
            "source": pin,
            "quantities": [
                {
                    "id": "seat_gap",
                    "nominal": {
                        "basis": "cad",
                        "metric": "distance",
                        "first": rows["guide"],
                        "second": rows["seat"],
                    },
                    "lower_offset_mm": -0.225,
                    "upper_offset_mm": 0.225,
                    "tolerance_evidence": evidence,
                }
            ],
            "stacks": [
                {"id": "probe_guide_clearance", "coefficients": {"seat_gap": 1}, "min_mm": 0.10}
            ],
        },
    )
    entry = result["stack_checks"][0]
    if not entry["nominal_check"]["passed"] or entry["worst_case"]["passed"]:
        raise ValueError("Nominal fit must pass while the worst-case stack fails")
    issues = await call("issue_list", {"handle": result["bundle"]["handle"]})
    issue = next(row for row in issues["issues"] if row["code"] == "TOLERANCE_LIMIT")
    if set(issue["occurrences"]) != {"guide", "seat"}:
        raise ValueError("The tolerance inspector lost its affected occurrences")
    return issue, await inspect(call, result["bundle"])


async def check_stale(call, pin):
    project, base = pin["project"], pin["revision"]
    branch = f"qa-options-{uuid4().hex[:8]}"
    await call("revision_branch", {"project": project, "name": branch, "revision": base})
    first = await preview(
        call,
        project,
        "wider-tab",
        base=base,
        branch=branch,
        operations=[dimension("tab", "width", 22)],
    )
    second = await preview(
        call,
        project,
        "larger-tube",
        base=base,
        branch=branch,
        operations=[dimension("tube", "radius", 2.8)],
    )
    await accept(call, project, first)
    try:
        await accept(call, project, second)
    except RuntimeError as exc:
        if "STALE_BASE" not in str(exc):
            raise
        head = await call("project_open", {"project": project, "branch": branch})
        if head["revision"] == first["revision"]:
            return {"code": "STALE_BASE", "current": head["revision"], "expected": base}
    raise ValueError("A stale preview was accepted or changed the branch head")


async def drawings_case(out, case):
    project, revision = case["project"], case["final"]["revision"]
    pin = {"kind": "native", "project": project, "revision": revision}
    part, z = SECTIONS[project]
    section = {"target": "part", "part": part, "section": {"axis": "z", "at_mm": z, "dxf": True}}
    if project == "probe-fixture":
        section["checks"] = [
            {"axis": axis, "nominal_mm": size, "tolerance_mm": 0.05}
            for axis, size in zip("xyz", (80, 52, 9), strict=True)
        ]
    async with workspace(out / project / "author", None) as call:
        drawings = await call(
            "drawing_generate", {"source": pin, "sheets": [{"target": "assembly"}, section]}
        )
        viewer = await call("revision_build", {"project": project, "revision": revision})
        review = {
            "artifacts": [await inspect(call, drawings)],
            "viewer": await inspect(call, viewer),
        }
        if project == "probe-fixture":
            issue, linked = await check_stock(call, pin, drawings)
            tolerance, stack = await check_tolerance(call, pin)
            review.update(
                stock=issue, tolerance=tolerance, stale_revision=await check_stale(call, pin)
            )
            review["artifacts"].extend([*linked, stack])
    (out / project / "review.json").write_text(json.dumps(review, indent=2) + "\n")
    print(project, "review files", flush=True)


async def run(out):
    cases = json.loads((out / "replay.json").read_text())
    reference = Path(mkdtemp(prefix="reference-review-", dir=out))
    tasks = [drawings_case(out, case) for case in cases if case["project"] in SECTIONS]
    results = await asyncio.gather(*tasks, replay_references(reference))
    (out / "reference-review.json").write_text(json.dumps(results[-1], indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    asyncio.run(run(args.workspace.resolve()))
