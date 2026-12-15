"""Read actionable issues from the signed files of a CAD review bundle."""

import json

from pydantic import Field

from .delivery import BundleRef, signed_bytes
from .packages import verified_manifest
from .study import digest


class ReviewIssueList(BundleRef):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=30, ge=1, le=100)


def report_file(root, manifest, name, default=None):
    if name not in manifest["sha256"]:
        return default
    return json.loads(signed_bytes(root, manifest, name))


def measuring_occurrences(rows):
    return sorted(
        {
            target
            for row in rows
            if row
            for key in ("first", "second")
            if (item := row.get(key))
            and (target := (item.get("reference") or {}).get("occurrence"))
        }
    )


def collect_issues(root, manifest):
    issues = []

    def add(
        code, category, title, evidence, action, occurrences=(), detail=None, severity="blocker"
    ):
        row = {
            "code": code,
            "category": category,
            "title": title,
            "severity": severity,
            "evidence": evidence,
            "action": action,
            "occurrences": sorted(set(occurrences)),
            "detail": detail or {},
        }
        row["id"] = digest({"run": manifest["run"], **row})[:24]
        issues.append(row)

    comparison = report_file(root, manifest, "robot-comparison.json", {})
    for case in comparison.get("cases", []):
        if case["failures"]:
            add(
                "ROBOT_CANDIDATE_REJECTED",
                "design",
                case["id"] + " · " + ", ".join(case["failures"]),
                "robot-comparison.json",
                "Inspect this candidate's geometry and its mission limits before reuse.",
                detail=case,
                severity="warning" if comparison.get("recommendation") else "blocker",
            )
    picture = report_file(root, manifest, "image-check.json", {})
    if picture and picture["status"] != "passed":
        add(
            "IMAGE_MISMATCH" if picture["status"] == "failed" else "IMAGE_DIMENSIONS",
            "design",
            "Picture projection or dimensions need review",
            "image-check.json",
            "Inspect image-match.png and confirm scale, openings and view.",
            detail=picture,
        )
    props = report_file(root, manifest, "properties.json", {})
    for filename in ("wiring.json", "trial-wiring.json"):
        wired = report_file(root, manifest, filename, {})
        for entry in wired.get("issues", ()):
            add(
                "HARNESS_" + entry["code"].upper(),
                "harness",
                entry["code"].replace("_", " ").capitalize(),
                filename,
                "Review endpoints, cable clearance, moving parts and electrical limits.",
                entry["targets"],
                entry,
            )
    saved = report_file(root, manifest, "design-checks.json", {})
    for entry in saved.get("checks", []):
        if not entry["passed"]:
            add(
                "DESIGN_CHECK_FAILED",
                "design",
                entry["detail"],
                "design-checks.json",
                "Resolve the failed project requirement and rebuild the revision.",
                entry["targets"] if entry["code"] in ("gap", "missing_occurrence") else (),
                {"code": entry["code"], "targets": entry["targets"]},
            )
    # Exact interference is recorded by the build; use preview entries if no properties are available.
    clashes = props.get("interferences")
    if clashes is None:
        clashes = [
            {
                "a": row["occurrences"][0],
                "b": row["occurrences"][1],
                "volume_mm3": row["volume_mm3"],
            }
            for row in manifest.get("issues", [])
            if row.get("code") == "SOLID_INTERFERENCE" and len(row.get("occurrences", ())) == 2
        ]
    occurrence_file = "properties.json" if "interferences" in props else "manifest.json"
    for row in clashes:
        add(
            "SOLID_INTERFERENCE",
            "geometry",
            "Solids intersect",
            occurrence_file,
            "Revise the overlapping geometry and rebuild the preview.",
            (row["a"], row["b"]),
            {"volume_mm3": row["volume_mm3"]},
        )
    for collision in manifest.get("issues", []):
        if collision.get("code") == "MODULE_INTERFERENCE":
            add(
                "MODULE_INTERFERENCE",
                "geometry",
                "Frame intersects vendor module",
                "vendor-fit.json",
                "Move the conflicting parts and repeat the vendor check.",
                collision["occurrences"],
                {"volume_mm3": collision["volume_mm3"]},
            )
    for part, report in props.get("profile_walls", {}).items():
        for check in report["checks"]:
            if check["passed"]:
                continue
            add(
                "PROFILE_WALL",
                "geometry",
                f"{part} {check['kind']} is below the required thickness",
                "properties.json",
                "Move the named cut or change its dimensions and repeat the preview.",
                [
                    name
                    for name, row in props.get("occurrences", {}).items()
                    if row.get("part") == part
                ],
                check | {"part": part, "required_mm": report["min_wall_mm"]},
            )
    for path in ["routing.json", "eda-export.json"]:
        routing = report_file(root, manifest, path, {})
        for test in routing.get("length_checks", []):
            if not test["passed"]:
                add(
                    "TRACE_LENGTH_MISMATCH",
                    "electrical",
                    "Trace length difference exceeds the limit",
                    path,
                    "Review placement and route both nets again.",
                    detail=test,
                )
        if routing.get("kicad", {}).get("status") in {"issues", "unavailable"}:
            add(
                "PCB_CHECK_INCOMPLETE",
                "electrical",
                "KiCad check failed or unavailable",
                path,
                "Inspect the KiCad report or repeat with the CLI installed.",
            )
        if routing.get("readback") and routing["readback"]["status"] != "checked_subset":
            add(
                "FAB_READBACK_INCOMPLETE",
                "manufacturing",
                "Fabrication file readback incomplete",
                path,
                "Inspect layer and drill evidence before use.",
            )
    for variant in report_file(root, manifest, "substitution-review.json", {}).get("variants", []):
        if variant["static"] != "within_inputs" or variant["cycles"] not in {
            "within_inputs",
            "not_run",
        }:
            add(
                "FASTENER_CHECK",
                "joint",
                variant["sku"] + " requires engineering review",
                "substitution-review.json",
                "Review fit and limiting load scenario for this candidate.",
                detail=variant,
            )
        if variant["flags"]:
            add(
                "FASTENER_OFFER",
                "sourcing",
                variant["sku"] + " has unresolved supply terms",
                "substitution-review.json",
                "Confirm date, pack size, stock and lead time.",
                detail=variant,
                severity="review",
            )
    repair = report_file(root, manifest, "repair-report.json", {})
    for row in repair.get("results", ()):
        if row["status"] == "blocked":
            code = row["code"]
            add(
                code,
                "geometry",
                code.replace("_", " ").capitalize(),
                "repair-report.json",
                "Inspect the affected source faces and review the repair settings.",
                row["occurrences"],
                {key: row[key] for key in ("free_edges", "nonmanifold_edges") if key in row},
            )
    if blocker := repair.get("readback_blocker"):
        add(
            "REPAIR_READBACK_FAILED",
            "exchange",
            "STEP readback rejected the candidate",
            "repair-report.json",
            "Review the readback diagnostic before continuing.",
            detail={"reason": blocker},
        )

    electronics = report_file(root, manifest, "ecad-fit.json", {})
    for row in electronics.get("issues", ()):
        code = row["code"]
        add(
            code,
            "electronics_fit",
            code.replace("_", " ").capitalize(),
            "ecad-fit.json",
            "Check the linked PCB and mechanical interface.",
            row.get("occurrences", ()),
            row,
        )
    validation = report_file(root, manifest, "eda-validation.json", {})
    for row in validation.get("issues", ()):
        code = row["code"]
        add(
            code,
            "electrical",
            code.replace("_", " ").capitalize(),
            "eda-validation.json",
            "Check the expected footprint face and pin nets.",
            ("pcb_" + row["ref"],),
            row,
        )
    for kind, check in validation.get("kicad", {}).get("checks", {}).items():
        if check["status"] == "issues":
            add(
                f"kicad_{kind}_violations",
                "electrical",
                f"KiCad {kind} rule violations",
                check["report"],
                "Review the signed KiCad report and correct the board or schematic.",
            )
    harness = report_file(root, manifest, "harness-fit.json", {})
    for candidate in harness.get("candidates", ()):
        if harness.get("selected") and candidate["id"] != harness["selected"]:
            continue
        for row in candidate["issues"]:
            code = row["code"]
            add(
                code,
                "harness",
                code.replace("_", " ").capitalize(),
                "harness-fit.json",
                "Check the pin mapping, service clearance and cable route.",
                row.get("occurrences", ()),
                {"route": candidate["id"], **row},
            )

    thermal = report_file(root, manifest, "thermal-result.json", {}).get("summary", {})
    if thermal.get("status") == "over_limit":
        add(
            "THERMAL_LIMIT",
            "thermal",
            "Peak temperature exceeds the limit",
            "thermal-result.json",
            "Review the thermal boundary conditions and revise the heat path before rerunning.",
            (thermal["occurrence"],),
            thermal,
        )
    elif thermal.get("status") == "unresolved_mesh":
        add(
            "THERMAL_MESH_UNRESOLVED",
            "thermal",
            "Temperature changes across mesh levels exceed the tolerance",
            "thermal-result.json",
            "Refine both meshes and check the specified temperatures again.",
            (thermal["occurrence"],),
            thermal,
        )

    machining = report_file(root, manifest, "cam-simulation.json", {})
    sequence_file = (
        "machining-review.json"
        if "machining-review.json" in manifest["sha256"]
        else "cam-sequence.json"
    )
    sequence = report_file(root, manifest, sequence_file, {})
    if "MACHINING_NOT_RUN" in manifest.get("warnings", []):
        add(
            "MACHINING_NOT_RUN",
            "manufacturing",
            "Machining plan could not be replayed",
            "revision-impact.json",
            "Check the part ID and failed design checks before machining.",
        )
    for row in sequence.get("issues", ()):
        add(
            row["code"],
            "manufacturing",
            f"Setup {row['station']} / " + row["code"].replace("_", " ").capitalize(),
            sequence_file,
            "Inspect that setup and earlier stock before repeating the sequence.",
            detail=row,
        )
    for row in machining.get("issues", ()):
        fixture = row.get("fixture")
        code = row["code"]
        add(
            code,
            "manufacturing",
            code.replace("_", " ").capitalize(),
            "cam-simulation.json",
            "Review the setup and rerun CAM simulation before posting.",
            (f"fixture_{fixture}:0",) if fixture else (),
            row,
        )

    geometry = report_file(root, manifest, "geometry-review.json", {})
    for row in geometry.get("measurements", ()):
        if row["passed"] is False:
            add(
                "GEOMETRY_LIMIT",
                "measurement",
                row["id"].replace("_", " ").capitalize(),
                "geometry-review.json",
                "Change the affected dimension or confirm the specified limit.",
                measuring_occurrences([row]),
                {key: row[key] for key in ("id", "value", "unit", "min_value", "max_value")},
            )
    tolerances = report_file(root, manifest, "tolerance-review.json", {})
    measured = {q["id"]: q.get("measurement") for q in tolerances.get("quantities", ())}
    for row in tolerances.get("stack_checks", ()):
        if not row["worst_case"]["passed"]:
            contributors = [entry["quantity"] for entry in row["sensitivity"]]
            add(
                "TOLERANCE_LIMIT",
                "tolerance",
                row["id"].replace("_", " ").capitalize(),
                "tolerance-review.json",
                "Review the largest contributors and rerun the tolerance stack.",
                measuring_occurrences([measured.get(key) for key in contributors]),
                {"id": row["id"], "limits": row["limits"], "worst_case": row["worst_case"]},
            )
    if "shop-packet.json" not in manifest["sha256"]:
        report = report_file(root, manifest, "drawing-report.json", {})
        for sheet in report.get("sheets", []):
            pattern = sheet.get("opening_inspection")
            if not pattern or pattern["passed"]:
                continue
            for check in pattern["checks"]:
                if check["passed"]:
                    continue
                add(
                    "DRAWING_OPENING_MISMATCH",
                    "drawing",
                    f"{sheet['target']} / {check['name']} / {check['status'].replace('_', ' ')}",
                    "drawing-report.json",
                    "Compare the CAD center and diameter with the mating requirement before machining.",
                    detail={"part": sheet["target"], "sheet": sheet["sheet"], **check},
                )
            if pattern["unmatched"]:
                add(
                    "DRAWING_OPENING_MISMATCH",
                    "drawing",
                    "Unassigned circular openings",
                    "drawing-report.json",
                    "Resolve every opening in the specified pattern.",
                    detail={
                        "part": sheet["target"],
                        "sheet": sheet["sheet"],
                        "unmatched": pattern["unmatched"],
                    },
                )
    review_file = (
        "release-preflight.json"
        if "release-preflight.json" in manifest["sha256"]
        else "shop-packet.json"
    )
    review = report_file(root, manifest, review_file, {})
    for row in review.get("issues", ()):
        target = row.get("target")
        add(
            row["id"],
            "release",
            row["id"].replace("_", " ").capitalize(),
            review_file,
            "Review the cited preflight evidence and rebuild the release packet.",
            row.get("occurrences", (target,) if target in props.get("occurrences", {}) else ()),
            {
                "target": target,
                **({"measurement": row["measurement"]} if "measurement" in row else {}),
            },
            severity="blocker" if row.get("severity") == "blocking" else "review",
        )

    represented = {item["code"] for item in issues}
    for warning in manifest.get("warnings", ()):
        if isinstance(warning, str) and warning not in represented:
            add(
                warning,
                "review",
                warning.replace("_", " ").capitalize(),
                "manifest.json",
                "Inspect the signed review evidence for this warning.",
                severity="review",
            )
    # Issue identity is pinned to this run and its evidence. Preserve one row per identical issue.
    return list({row["id"]: row for row in issues}.values())


def issue_list(request: ReviewIssueList):
    root, manifest, _, manifest_hash = verified_manifest(request.handle)
    rows = collect_issues(root, manifest)
    end = request.offset + request.limit
    return {
        "run": manifest["run"],
        "revision": manifest.get("revision"),
        "manifest_sha256": manifest_hash,
        "issues": rows[request.offset : end],
        "total": len(rows),
        "next_offset": end if end < len(rows) else None,
    }
