"""Pin one accepted native revision, trace its impact and rebuild the requested evidence."""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Handle
from .bom import BOM, BOMInputs, stage_bom
from .cad_evidence import NativeCADSource, native_pin
from .cam_sequence import CamSequence, simulate_pinned
from .delivery import copy_checked, signed_bytes
from .drawings import Drawings, DrawingSheet, stage_drawings
from .native_assembly import Fit, Pair
from .packages import build_record, publish, save, verified_manifest, verified_record
from .revisions import Materialize, Read, load

DOMAINS = [
    "joints",
    "interference",
    "clearance",
    "wiring",
    "cost",
    "drawings",
    "simulation",
    "manufacturing",
]


class Recheck(Materialize):
    previous_review: Handle | None = Field(
        default=None,
        description="Signed revision_recheck handle for the immediate parent. Replay its sheets, pricing inputs, gap pairs, SPICE flag and indexed machining plan. Do not supply overrides.",
    )
    purchasing: BOMInputs = Field(default_factory=BOMInputs)
    sheets: list[DrawingSheet] = Field(
        default_factory=lambda: [DrawingSheet(target="assembly")], min_length=1, max_length=16
    )
    pairs: list[Pair] = Field(default_factory=list, max_length=16)
    machining: CamSequence | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="An optional indexed machining plan on this native revision. A parent replay keeps tool coordinates and checks them on the new STEP.",
    )

    @model_validator(mode="after")
    def pin_machining(self):
        if self.machining and self.machining.source != NativeCADSource(
            kind="native", project=self.project, branch=self.branch, revision=self.revision
        ):
            raise ValueError("Machining plan must reference this project, branch and revision")
        return self


def impact(record, branch):
    """Compiler fingerprints include dependencies, even when a consumer's inputs are unchanged."""
    parent = record["parent"]
    prior = load(Read(project=record["project"], branch=branch, revision=parent)) if parent else {}
    old = prior.get("plan", {}).get("model", {}).get("features", {})
    new = record["plan"]["model"]["features"]
    direct = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
    changed = record["changed"]
    inherited = [k for k in changed if k.startswith("feature.") and k[8:] not in direct]
    removed = set(prior.get("source", {}).get("profile_rules", {})) - set(
        record["source"].get("profile_rules", {})
    )
    return {
        "parent": parent,
        "direct_features": direct,
        "dependent_features": inherited,
        "affected_parts": [k[5:] for k in changed if k.startswith("part.")],
        "affected_occurrences": [k[11:] for k in changed if k.startswith("occurrence.")],
        "design_checks_changed": prior.get("metadata", {}).get("design_checks")
        != record.get("metadata", {}).get("design_checks"),
        "removed_wall_guards": sorted(removed & set(record["plan"]["model"]["parts"])),
        "invalidate_prior_evidence": DOMAINS
        if parent
        and (
            changed
            or prior["source"] != record["source"]
            or prior.get("metadata") != record.get("metadata")
        )
        else [],
        "policy": "Review evidence is revision-specific. Invalidation is conservative and does not imply a test existed or applies.",
    }


def opening_changes(before, after):
    # Drawing IDs such as C2 can be renumbered when holes are removed.
    # Compare actual geometry without inferring a one-to-one correspondence.
    def locations(report):
        return {
            (
                s["target"],
                *(round(v, 6) for v in opening["center_mm"]),
                round(opening["diameter_mm"], 6),
            )
            for s in report.get("sheets", [])
            for opening in s["openings"]
        }

    def rows(items):
        return [
            {"part": p, "center_mm": [x, y, z], "diameter_mm": d} for p, x, y, z, d in sorted(items)
        ]

    a, b = locations(before), locations(after)
    return {"removed": rows(a - b), "added": rows(b - a)}


def replay(request, record):
    if not request.previous_review:
        return request, None, None
    if request.model_fields_set & {"sheets", "purchasing", "pairs", "verify_spice", "machining"}:
        raise ValueError("Use previous_review alone or provide a fresh review plan")
    root, manifest, _, digest = verified_manifest(request.previous_review)
    if manifest.get("status") != "revision_review" or manifest.get("revision") != record["parent"]:
        raise ValueError("Select a signed review of the immediate parent")
    plan = Recheck.model_validate_json(signed_bytes(root, manifest, "recheck-request.json"))
    if plan.project != request.project or plan.revision != record["parent"]:
        raise ValueError("Review belongs to another project or revision")
    # Always re-age supplier snapshots. A historical as-of date could mask an expired quote.
    current = plan.model_copy(
        update={
            "revision": request.revision,
            "branch": request.branch,
            "previous_review": None,
            "purchasing": plan.purchasing.model_copy(update={"as_of": None}),
        }
    )
    if current.machining:
        source = NativeCADSource(
            kind="native", project=current.project, revision=current.revision, branch=current.branch
        )
        current.machining = CamSequence(
            setups=[
                setup.model_copy(update={"source": source}) for setup in current.machining.setups
            ]
        )
    previous = (
        json.loads(signed_bytes(root, manifest, "drawing-report.json"))
        if "drawing-report.json" in manifest["sha256"]
        else None
    )
    return current, previous, digest


def revision_recheck(request: Recheck) -> dict[str, object]:
    """Rebuild one accepted revision. Trace changed features and invalidate prior evidence. Regenerate BOM, requested drawings, clearances, optional indexed machining and enclosure SPICE. Review only."""
    record = verified_record(request)
    request, previous, prior_digest = replay(request, record)
    source = NativeCADSource(
        kind="native", project=request.project, branch=request.branch, revision=request.revision
    )
    pinned = native_pin(source, record)
    if not pinned.occurrences or len(pinned.occurrences) > 2048:
        raise ValueError("Choose 1 to 2048 occurrences for a BOM")
    if any(s.target == "assembly" for s in request.sheets) and len(pinned.occurrences) > 256:
        raise ValueError("Choose part sheets above 256 occurrences")
    impact_report = impact(record, request.branch)
    missing = sorted({s.part for s in request.sheets if s.part and s.part not in pinned.parts})
    absent = sorted(
        {
            name
            for pair in request.pairs
            for name in (pair.first, pair.second)
            if name not in pinned.occurrences
        }
    )
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        built = build_record(root, record, request.verify_spice, keep_failed=True)
        checks = dict.fromkeys(DOMAINS, "not_run")
        if saved := built.get("design_checks"):
            checks["design_checks"] = "passed" if saved["passed"] else "failed"
        checks["interference"] = "failed" if built["interference_count"] else "passed"
        checks["joints"] = "solved" if built.get("mates") else "no_mate_solution"
        if request.verify_spice:
            checks["simulation"] = "enclosure_spice_only"
        if (root / "wiring.json").exists():
            wiring = json.loads((root / "wiring.json").read_text())
            checks["wiring"] = "passed" if wiring["summary"]["passed"] else "failed"
        if "swerve" in built and (root / "wiring.csv").exists():
            checks["wiring"] = "swerve_plan_only"
        if absent:
            checks["clearance"] = "dangling_occurrences"
            built["warnings"].append("DANGLING_CLEARANCE")
        elif request.pairs:
            fit = Fit(
                project=request.project,
                branch=request.branch,
                revision=request.revision,
                pairs=request.pairs,
            )
            save(root, "fit-request.json", fit.model_dump())
            worker("native_fit", root)
            built["fit"] = json.loads((root / "fit.json").read_text())
            passed = all(row["passed"] for row in built["fit"]["pairs"])
            checks["clearance"] = "passed" if passed else "failed"
            if not passed:
                built["warnings"].append("ASSEMBLY_CLEARANCE")
        pattern = None
        if missing:
            checks["drawings"] = "dangling_parts"
            built["warnings"].append("DANGLING_DRAWING")
        else:
            drawing = Drawings(source=source, sheets=request.sheets)
            report = stage_drawings(root, pinned, drawing, built, True)
            if previous is not None:
                pattern = opening_changes(previous, report)
                if any(pattern.values()):
                    built["warnings"].append("CHANGED_HOLE_PATTERN")
            checks["drawings"] = "review_only" if report["span_checks_passed"] else "span_mismatch"
            if report["opening_checks_passed"] is False:
                checks["drawings"] = (
                    "opening_mismatch"
                    if report["span_checks_passed"]
                    else "span_and_opening_mismatch"
                )
        bom = BOM(source=source, **request.purchasing.model_dump())
        today = date.fromisoformat(bom.as_of) if bom.as_of else datetime.now(UTC).date()
        stage_bom(root, pinned, bom, built, today)
        checks["cost"] = (
            "review_required"
            if ("BOM_REVIEW_REQUIRED" in built["warnings"] or not built["bom"]["order_lines"])
            else "quoted_lines_only"
        )
        if request.machining:
            part = request.machining.setups[0].part
            if part not in pinned.parts or built.get("rejected"):
                checks["manufacturing"] = (
                    "dangling_part" if part not in pinned.parts else "design_blocked"
                )
                built["warnings"].append("MACHINING_NOT_RUN")
            else:
                simulation = simulate_pinned(request.machining, pinned, root)
                origin, index, _, fingerprint = verified_manifest(simulation["handle"])
                report = simulation["report"]
                checks["manufacturing"] = report["status"]
                if report["status"] != "passed":
                    built["warnings"].append("MACHINING_BLOCKED")
                built["machining_review"] = {
                    "part": part,
                    "status": report["status"],
                    "handle": simulation["handle"],
                }
                save(
                    root,
                    "machining-review.json",
                    {k: v for k, v in report.items() if k != "files"}
                    | {"manifest_sha256": fingerprint},
                )
                for station in report["stations"]:
                    name = f"setup-{station['station']}-assembly.glb"
                    if name in index["sha256"]:
                        copy_checked(origin, index, name, root / name)
        if impact_report["removed_wall_guards"]:
            built["warnings"].append("PROFILE_RULE_REMOVED")
        summary = {
            "revision": request.revision,
            "impact": impact_report,
            "parent_review_sha256": prior_digest,
            "opening_changes": pattern,
            "evidence": checks,
            "missing_parts": missing,
            "missing_occurrences": absent,
            "warnings": built["warnings"],
            "release_authorized": False,
        }
        save(root, "recheck-request.json", request.model_dump())
        save(root, "revision-impact.json", summary)
        compact = summary.copy()
        if pattern:
            compact["opening_changes"] = {
                k: {"count": len(v), "sample": v[:12]} for k, v in pattern.items()
            }
        built.update(
            status="revision_review",
            project=request.project,
            branch=request.branch,
            recheck=compact,
        )
        return publish(root, record, built)
