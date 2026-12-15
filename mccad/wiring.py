"""Revision-bound wiring checks for branched cable assemblies."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .api import outputs, worker
from .packages import build_record, publish, save, verified_record
from .revisions import Materialize
from .wiring_spec import WiringPlan


class HarnessAssembly(Materialize):
    wiring: WiringPlan | None = None


def harness_assembly(request: HarnessAssembly) -> dict[str, object]:
    """Route paired wires on a native assembly. Reopen wired STEP, check pins, tangent bends, travel, clearances and DC drop, and return a cut list. Omit wiring to inspect a saved design."""
    record = verified_record(request)
    retained = record.get("metadata", {}).get("design_checks", {}).get("wiring")
    if not retained and not request.wiring:
        raise ValueError("Provide a wiring plan or choose a revision with a saved plan")
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        result = build_record(root, record, request.verify_spice, keep_failed=True)
        if request.wiring:
            save(root, "harness-request.json", request.wiring.model_dump())
            worker("wired_geometry", root)
        report = json.loads(
            (root / ("trial-wiring.json" if request.wiring else "wiring.json")).read_text()
        )
        result["branch_harness"] = report["summary"] | {
            "trial": bool(request.wiring),
            "assembly_interferences": result["interference_count"],
        }
        if not report["summary"]["passed"]:
            result["warnings"].append("HARNESS_REVIEW")
        return publish(
            root,
            record,
            result
            | {
                "project": request.project,
                "branch": request.branch,
                "status": "branch_harness_review",
            },
        )
