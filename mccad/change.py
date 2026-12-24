"""Preview a CAD command with the exact kernel, then commit its signed result."""

import hashlib
import hmac
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import TypeAdapter

from .api import outputs
from .assembly_edit import Handle
from .brief_checks import review
from .delivery import signed_bytes
from .packages import build_record, publish, save, verified_manifest
from .rejected import clashes
from .revision_merge import MergeConflict
from .revisions import Command, Conflict, Merge, Project, Sha, commit, trial_record
from .study import digest
from .validation import Strict


class Accept(Strict):
    preview: Handle
    project: Project
    revision: Sha


def previous_preview(request, handle):
    root, manifest, _, _ = verified_manifest(handle)
    if manifest.get("status") != "preview" or (
        manifest.get("project"),
        manifest.get("branch", "main"),
        manifest.get("base"),
    ) != (request.project, request.branch, request.base):
        raise ValueError(
            "The preceding checkpoint must share the project, branch and base revision"
        )
    return manifest["run"], json.loads(signed_bytes(root, manifest, "plan.json"))["placements"]


def placement_changes(before, after):
    result = []
    for name in sorted(before.keys() & after.keys()):
        old, new = before[name], after[name]
        moved = [round(b - a, 6) for a, b in zip(old["origin"], new["origin"], strict=True)]
        rotated = old["rotation"] != new["rotation"]
        if any(moved) or rotated:
            result.append({"occurrence": name, "translation_mm": moved, "rotated": rotated})
    return result[:60]


def missing_evidence(request, compared_to, root):
    """Stop an apparently valid preview from quietly dropping fitted equipment checks."""
    from .design_review import local_handle
    from .revisions import Read, Restore, read

    if isinstance(request, Restore):
        return []
    requirements = []
    if request.base:
        requirements.append(
            read(Read(project=request.project, branch=request.branch, revision=request.base))[
                "source"
            ].get("swerve")
            or {}
        )
    if compared_to:
        before, manifest, *_ = verified_manifest(local_handle(compared_to))
        if "source.json" in manifest["sha256"]:
            requirements.append(
                json.loads(signed_bytes(before, manifest, "source.json")).get("swerve") or {}
            )
    required = set()
    for previous in requirements:
        if previous.get("outfit"):
            required.update(["electrical.json", "drawing-check.json", "loads.json", "wiring.csv"])
        if previous.get("include_vendor_step"):
            required.add("vendor-fit.json")
    return sorted(name for name in required if not (root / name).is_file())


def preview(
    request: Command,
    *,
    brief=None,
    chat_review=False,
    phase=None,
    previous=None,
    label=None,
    compared_to=None,
    picture_reference=None,
):
    from .recheck import impact

    record = trial_record(request)
    changeset = impact(record, request.branch)
    prior_run, prior_placements = previous_preview(request, previous) if previous else (None, {})
    changes = placement_changes(prior_placements, record["plan"]["placements"])
    revision = digest(record)
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        result = build_record(root, record, keep_failed=True)
        issues = clashes(root)
        model = record["plan"]["model"]
        refs = {
            k: o["role"]
            for k, o in model["occurrences"].items()
            if o.get("role", "product") != "product"
        }
        result["scope"] = {
            "reference_roles": refs,
            "pose": record["plan"].get("study_pose"),
            "motion": "not tested",
            "types": len({o["part"] for k, o in model["occurrences"].items() if k not in refs}),
            "pieces": len(model["occurrences"]) - len(refs),
        }
        if previous:
            before, old, *_ = verified_manifest(previous)
            prior = json.loads(signed_bytes(before, old, "plan.json"))["model"]
            old_objects = prior["occurrences"]
            now = model["occurrences"]
            result["removed_occurrences"] = sorted(old_objects.keys() - now.keys())
            result["changed_part_ids"] = sorted(
                k
                for k in old_objects.keys() & now.keys()
                if old_objects[k]["part"] != now[k]["part"]
            )
            result["repaired_pairs"] = []

            def volumes(events):
                return {
                    tuple(sorted(row["occurrences"])): row["volume_mm3"]
                    for row in events
                    if row.get("occurrences") and "volume_mm3" in row
                }

            prior_vol = volumes(old.get("issues", []))
            for issue in issues:
                pair = tuple(sorted(issue.get("occurrences", [])))
                if pair in prior_vol:
                    issue["previous_mm3"] = prior_vol[pair]
            for pair in sorted(prior_vol.keys() - volumes(issues).keys()):
                result["repaired_pairs"].append(
                    {
                        "occurrences": list(pair),
                        "previous_mm3": prior_vol[pair],
                        "status": "absent"
                        if set(pair) - now.keys()
                        else "no current overlap reported",
                    }
                )
        result["interference_count"] = len(issues)
        if compared_to:
            result["compared_to"] = compared_to
        if result.get("rejected"):
            phase = "fit"
            label = "Rejected · " + ", ".join(result["rejected"])[:110]
        verification = (
            review(root, *brief, wireframe=phase == "wireframe") if brief is not None else None
        )
        if walls := result.get("profile_walls"):
            from .brief_checks import evidence, report

            checks = (verification or {}).get("checks", [])
            for part, wall in walls.items():
                limiting = wall["limiting"]
                detail = f"{limiting['kind']} at {', '.join(limiting['features'])} measures {limiting['mm']:.3f} mm against {wall['min_wall_mm']:.3f} mm required"
                if not wall["passed"]:
                    label = "Rejected · " + detail
                if verification is not None:
                    checks.append(
                        evidence(
                            "Profile wall · " + part,
                            "passed" if wall["passed"] else "failed",
                            detail,
                        )
                    )
            if verification is not None:
                verification = report(checks, verification.get("step_sha256"))
                save(root, "brief-checks.json", verification)
        if result.get("design_checks"):
            from .brief_checks import evidence, report

            saved = result["design_checks"]
            checks = (verification or {}).get("checks", [])
            contract = brief[1] if brief else None
            explicit = contract.checks if contract else []
            limits = record["metadata"]["design_checks"]
            gaps = {
                frozenset((p["first"], p["second"])): p["minimum_mm"]
                for p in limits.get("gaps", [])
            }
            for row in saved["checks"]:
                if row["passed"] and any(
                    (
                        row["code"] == "mass"
                        and c.kind == "mass"
                        and c.maximum <= limits["max_mass_g"]
                    )
                    or (
                        row["code"] == "gap"
                        and c.kind == "occurrence_gap"
                        and frozenset((c.first, c.second)) == frozenset(row["targets"])
                        and c.minimum >= gaps[frozenset(row["targets"])]
                    )
                    for c in explicit
                ):
                    continue
                checks.append(
                    evidence(
                        "Saved " + row["code"].replace("_", " "),
                        "passed" if row["passed"] else "failed",
                        row["detail"],
                    )
                )
            verification = report(checks, saved["step_sha256"])
            save(root, "brief-checks.json", verification)
            if not saved["passed"]:
                label = (
                    "Rejected · "
                    + next(x["detail"] for x in saved["checks"] if not x["passed"])[:110]
                )
        if changeset["removed_wall_guards"] and phase is None:
            phase = "fit"
            label = "Missing profile checks on " + ", ".join(changeset["removed_wall_guards"])[:96]
            result.setdefault("rejected", []).append("PROFILE_RULE_REMOVED")
        if phase is None and (missing := missing_evidence(request, compared_to or prior_run, root)):
            from .brief_checks import evidence, report

            checks = (verification or {}).get("checks", [])
            checks.append(
                evidence(
                    "Fitted design checks",
                    "unverified",
                    "Rebuild the fitted source to restore " + ", ".join(missing),
                )
            )
            verification = report(checks, (verification or {}).get("step_sha256"))
            save(root, "brief-checks.json", verification)
        if picture_reference:
            from .brief_checks import evidence, report
            from .picture import check_picture

            match = check_picture(root, picture_reference)
            result["image_check"] = match
            detail = f"Projected overlap {match['iou']:.1%}, {match['seen_openings']} of {match['expected_openings']} visible openings."
            if front := match.get("front"):
                detail += f" Front overlap {front['iou']:.1%}, {front['matched_openings']} of {front['expected_openings']} matched openings."
            if right := match.get("right"):
                detail += f" Right overlap {right['iou']:.1%}, {right['matched_openings']} of {right['expected_openings']} matched openings."
            if not match["dimensions_supplied"]:
                detail += " Supply the reference width and any missing extrusion thickness."
            if match["status"] == "failed":
                detail += " Check " + ", ".join(k for k, v in match["checks"].items() if not v)
            checks = (verification or {}).get("checks", [])
            checks.append(evidence("Picture comparison", match["status"], detail))
            verification = report(checks, match["step_sha256"])
            save(root, "brief-checks.json", verification)
        if (
            len(model["occurrences"]) > 1
            and phase in (None, "fit")
            and (root / "assembly.step").is_file()
        ):
            from .assembly_inspection import inspect_folder

            # Only named, rebuilt STEP geometry can supply this receipt.
            # An advisory observation is never a mate or approval.
            try:
                result["assembly_check"] = inspect_folder(root)
            except (RuntimeError, ValueError, OSError, KeyError, TypeError):
                (root / "assembly-verification.json").unlink(missing_ok=True)
                result["assembly_check"] = {
                    "status": "incomplete",
                    "headline": "Independent fit check unavailable · inspect a smaller assembly",
                }
        save(root, "command.json", request.model_dump())
        lineage = {key: record[key] for key in ("merge_parent", "restored_from") if key in record}
        return publish(
            root,
            record | {"revision": revision},
            result
            | {
                "status": "preview",
                "project": request.project,
                "base": request.base,
                **({"branch": request.branch} if request.branch != "main" else {}),
                **lineage,
                "changed": record["changed"],
                "impact": changeset,
                "issues": issues,
                **({"iteration_phase": phase} if phase else {}),
                **({"label": label} if label else {}),
                **(
                    {"previous_checkpoint": prior_run, "placement_changes": changes}
                    if prior_run
                    else {}
                ),
                "can_commit": phase is None
                and not result["interference_count"]
                and (verification is None or verification["status"] == "passed"),
                **({"brief_checks": verification} if verification is not None else {}),
                **(
                    {"review_mode": "brief" if brief is not None else "geometry"}
                    if chat_review
                    else {}
                ),
            },
        )


def accept(request: Accept):
    root, manifest, _, _ = verified_manifest(request.preview)
    if manifest.get("status") != "preview":
        raise Conflict("PREVIEW_REQUIRED: supply the handle of a checked change preview")
    if manifest["project"] != request.project or manifest["revision"] != request.revision:
        raise Conflict("PREVIEW_MISMATCH: project or revision differs from the selected preview")
    if manifest.get("iteration_phase"):
        raise Conflict("ITERATION_PREVIEW: choose a final option to apply")
    if manifest.get("brief_checks", {}).get("status", "passed") != "passed":
        raise Conflict(
            "BRIEF_CHECKS: resolve the failed or unverified requirements before applying"
        )
    if not manifest["can_commit"]:
        raise Conflict("SOLID_INTERFERENCE: resolve the preview interferences before committing")
    command = (root / "command.json").read_bytes()
    if not hmac.compare_digest(
        hashlib.sha256(command).hexdigest(), manifest["sha256"]["command.json"]
    ):
        raise Conflict("PREVIEW_CHANGED: command digest does not match the approved preview")
    return commit(TypeAdapter(Command).validate_json(command), reviewed_revision=request.revision)


def preview_merge(request: Merge):
    try:
        return preview(request)
    except MergeConflict as exc:
        return exc.details | {
            "project": request.project,
            "branch": request.branch,
            "base": request.base,
            "source_head": request.source_head,
        }
