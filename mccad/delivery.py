"""Collect the checked artifacts of one accepted CAD revision for shop review."""

import csv
import hashlib
import json
import mimetypes
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field, model_validator

from .api import outputs
from .assembly_edit import Handle
from .cad_evidence import NativeCADSource, pin_cad
from .engineering_evidence import RequiredEvidence, collect_records
from .packages import publish_files, save, sha, verified_manifest
from .project_archive import write_archive
from .revisions import FeatureID
from .validation import Strict

Profile = Literal["mill_review", "router_review"]
Evidence = Literal["structural", "thermal", "fasteners", "motion"]


class BundleRef(Strict):
    handle: Handle


class FabricationPacket(Strict):
    source: NativeCADSource
    profile: Profile
    drawings: Handle
    bom: Handle
    required_machining: list[FeatureID] = Field(
        default_factory=list,
        max_length=12,
        description="Part IDs that must have passing revision-bound cam_sequence reports.",
    )
    machining: dict[FeatureID, Handle] = Field(
        default_factory=dict,
        max_length=12,
        description="Signed cam_sequence handles by manufactured part ID.",
    )
    required_evidence: list[Evidence] = Field(default_factory=list, max_length=4)
    evidence: dict[Evidence, Handle] = Field(default_factory=dict, max_length=4)
    evidence_records: list[Handle] = Field(default_factory=list, max_length=16)
    required_records: list[RequiredEvidence] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def unique_evidence(self):
        if len(set(self.required_machining)) != len(self.required_machining):
            raise ValueError("Declare each machining requirement once")
        if len(set(self.required_evidence)) != len(self.required_evidence):
            raise ValueError("Declare each required evidence kind once")
        if len({record.id for record in self.required_records}) != len(self.required_records):
            raise ValueError("Declare each required record ID once")
        if len(set(self.evidence_records)) != len(self.evidence_records):
            raise ValueError("Attach each evidence handle once")
        return self


def signed_bytes(root, manifest, name):
    if name not in manifest["sha256"]:
        raise ValueError(f"Signed bundle does not contain {name}")
    path = root / name
    if not path.is_file():
        raise ValueError(f"Signed file is missing: {name}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != manifest["sha256"][name]:
        raise ValueError(f"Signed file has changed: {name}")
    return data


def copy_checked(source, manifest, name, destination):
    expected = manifest["sha256"].get(name)
    if not expected or not (source / name).is_file():
        raise ValueError(f"Signed file is missing: {name}")
    shutil.copyfile(source / name, destination)
    if sha(destination) != expected:
        raise ValueError(f"Signed file has changed: {name}")


def file_records(folder, file_map):
    return [
        {
            "name": name,
            "sha256": fingerprint,
            "bytes": (folder / name).stat().st_size,
            "media_type": mimetypes.guess_type(name)[0] or "application/octet-stream",
        }
        for name, fingerprint in sorted(file_map.items())
    ]


def verify_files(folder, manifest):
    for name, expected in manifest["sha256"].items():
        if not (folder / name).is_file() or sha(folder / name) != expected:
            raise ValueError(f"Signed file is missing or changed: {name}")


def artifact_manifest(request: BundleRef):
    folder, manifest, raw, fingerprint = verified_manifest(request.handle)
    verify_files(folder, manifest)
    return {
        **{
            k: manifest[k]
            for k in ("run", "status", "source", "project", "revision", "branch")
            if k in manifest
        },
        "manifest_sha256": fingerprint,
        "manifest_bytes": len(raw),
        "files": file_records(folder, manifest["sha256"]),
    }


def input_bundle(handle, status, report_name, pin, source_key="source"):
    folder, manifest, _, fingerprint = verified_manifest(handle)
    reused = manifest.get("status") == "revision_review" and status in {
        "drawing_review",
        "bom_review",
    }
    if status and manifest.get("status") != status and not reused:
        raise ValueError(f"Select a signed {status} bundle")
    report = json.loads(signed_bytes(folder, manifest, report_name))
    if report.get(source_key) != pin:
        raise ValueError(f"{report_name} references a different project, branch or revision")
    return folder, manifest, fingerprint, report


def inspect_dimensions(root, drawing):
    columns = (
        "target",
        "frame",
        "sheet",
        "axis",
        "nominal_mm",
        "tolerance_mm",
        "cad_mm",
        "cad_within_tolerance",
        "measured_mm",
        "measurement_uncertainty_mm",
        "instrument",
    )
    with (root / "inspection-plan.csv").open("w", newline="", encoding="utf-8") as stream:
        table = csv.writer(stream)
        table.writerow(columns)
        for sheet in drawing["sheets"]:
            for check in sheet["span_checks"]:
                table.writerow(
                    (
                        sheet["target"],
                        sheet["frame"],
                        sheet["sheet"],
                        check["axis"],
                        check["nominal_mm"],
                        check["tolerance_mm"],
                        check["actual_mm"],
                        check["passed"],
                        "",
                        "",
                        "",
                    )
                )

            if pattern := sheet.get("opening_inspection"):
                for check in pattern["checks"]:
                    actual = check["actual"]
                    for axis, nominal, tol, value, passed in (
                        (
                            "radial_error",
                            0,
                            check["center_tolerance_mm"],
                            check.get("center_error_mm"),
                            check.get("center_passed", False),
                        ),
                        (
                            "diameter",
                            check["diameter_mm"],
                            check["diameter_tolerance_mm"],
                            actual and actual["diameter_mm"],
                            check.get("diameter_passed", False),
                        ),
                    ):
                        table.writerow(
                            (
                                sheet["target"],
                                sheet["frame"],
                                sheet["sheet"],
                                check["name"] + "." + axis,
                                nominal,
                                tol,
                                value,
                                passed,
                                "",
                                "",
                                "",
                            )
                        )


def packet_checks(drawing, drawing_index, bill, cad, profile):
    issues = []

    def flag(id, target=None, *, exception=False, measurement=None):
        issue = {"id": id, "target": target, "severity": "review" if exception else "blocking"}
        if measurement:
            issue["measurement"] = measurement
        issues.append(issue)

    if drawing_index["solids"] != len(cad.occurrences) or drawing_index["interference_count"]:
        flag("assembly_geometry_unresolved")
    if any(warn.startswith("MASS_") for warn in drawing_index["warnings"]):
        flag("mass_requirement_unresolved")
    if not any(sheet["frame"] == "assembly" for sheet in drawing["sheets"]):
        flag("assembly_drawing_missing")
    sheet_index = {}
    for sheet in drawing["sheets"]:
        if sheet["frame"] == "part":
            sheet_index.setdefault(sheet["target"], []).append(sheet)
        for row in sheet["span_checks"]:
            if not row["passed"]:
                flag(f"dimension_{row['axis']}_outside_tolerance", sheet["target"], measurement=row)
        if (pattern := sheet.get("opening_inspection")) and not pattern["passed"]:
            flag(
                "opening_pattern_mismatch",
                sheet["target"],
                measurement={
                    "sheet": sheet["sheet"],
                    "failed": [c["name"] for c in pattern["checks"] if not c["passed"]],
                    "unmatched": pattern["unmatched"],
                },
            )
    if {row["id"] for row in bill["occurrences"]} != cad.occurrences:
        flag("bom_occurrence_mismatch")
    if bill["summary"]["unknown_mass_occurrences"]:
        flag("bom_missing_mass")
    process = {"mill_review": "mill", "router_review": "router"}[profile]
    made = [row for row in bill["parts"] if row["method"] == "make"]
    if not made:
        flag("no_manufactured_parts")
    for row in bill["issues"]:
        flag("bom_" + row["code"], row["part"])
    for row in made:
        part = row["id"]
        if row["assignment"]["process"] != process:
            flag("manufacturing_process_mismatch", part)
        if not row["assignment"].get("blank_mm"):
            flag("machining_blank_missing", part)
        if not row["assignment"].get("stock_sku"):
            flag("stock_source_unconfirmed", part, exception=True)
        sheets = sheet_index.get(part, [])
        if any(s["openings"] for s in sheets) and not any(
            s.get("opening_inspection") for s in sheets
        ):
            flag("opening_pattern_unchecked", part, exception=True)
        if not sheets:
            flag("part_drawing_missing", part)
            continue
        if {entry["axis"] for sheet in sheets for entry in sheet["span_checks"]} != set("xyz"):
            flag("part_inspection_spans_missing", part)
        if profile == "router_review" and not any(
            section["axis"] == "z" and section.get("dxf_readback")
            for sheet in sheets
            if (section := sheet["section"])
        ):
            flag("router_xy_section_missing", part)
    for order in bill["orders"]:
        for reason in order["flags"]:
            flag("supplier_" + reason, order["sku"], exception=True)
    return issues


EVIDENCE_FILES = {
    "structural": ("structural_review", "analysis-result.json", "structural", "within_limits"),
    "thermal": ("thermal_review", "thermal-result.json", "thermal", "within_limits"),
    "fasteners": ("joint_review", "joint-case.json", "joint_check", "within_inputs"),
    "motion": (None, "motion-case.json", "native_motion", "clear"),
}


def collect_evidence(request, pin, folder, issues):
    evidence = []
    for kind in sorted(set(request.required_evidence) - request.evidence.keys()):
        issues.append({"id": "required_evidence_missing", "target": kind, "severity": "blocking"})
    for kind, handle in sorted(request.evidence.items()):
        status, name, summary_key, pass_value = EVIDENCE_FILES[kind]
        origin, index, fingerprint, _ = input_bundle(
            handle,
            status,
            name,
            pin,
            "pin" if kind == "fasteners" else "source",
        )
        result = index.get(summary_key, {}).get("status")
        if result != pass_value:
            issues.append(
                {"id": "engineering_case_unresolved", "target": kind, "severity": "blocking"}
            )
        evidence.append({"kind": kind, "status": result, "bundle_manifest_sha256": fingerprint})
        copy_checked(origin, index, name, folder / name)
        if kind == "fasteners":
            copy_checked(origin, index, "joint-check.json", folder / "joint-check.json")
        if kind == "motion":
            copy_checked(origin, index, "motion.json", folder / "motion.json")
    return evidence


def collect_machining(request, pin, folder, issues, bill):
    assigned = {r["id"]: r["assignment"] for r in bill["parts"] if r["method"] == "make"}
    cases = []
    for part in sorted(set(request.required_machining) - request.machining.keys()):
        issues.append({"id": "machining_sequence_missing", "target": part, "severity": "blocking"})
    for part, handle in request.machining.items():
        origin, index, fingerprint, report = input_bundle(
            handle, "cam_sequence", "cam-sequence.json", pin
        )
        if report["part"] != part or part not in assigned:
            raise ValueError("Indexed machining evidence must match a manufactured part")
        spec = assigned[part]
        if spec["process"] not in ("mill", "router"):
            raise ValueError("Indexed machining applies to a mill or router")
        blank = spec.get("blank_mm") or []
        if len(blank) != 3 or any(
            abs(a - b) > 1e-6 for a, b in zip(blank, report["stock_dimensions_mm"], strict=True)
        ):
            issues.append({"id": "cam_blank_mismatch", "target": part, "severity": "blocking"})
        if spec["material"] != report["stock_material"]:
            issues.append({"id": "cam_material_mismatch", "target": part, "severity": "blocking"})
        if report["status"] != "passed":
            issues.append(
                {"id": "machining_sequence_failed", "target": part, "severity": "blocking"}
            )
        cases.append({"part": part, "status": report["status"], "manifest_sha256": fingerprint})
        copy_checked(origin, index, "cam-sequence.json", folder / f"indexed-{part}-report.json")
        for name, checksum in report["files"].items():
            if not re.fullmatch(r"[a-z0-9-]+\.(?:json|step|glb)", name) or checksum != index[
                "sha256"
            ].get(name):
                raise ValueError("Invalid indexed machining artifact")
            copy_checked(origin, index, name, folder / f"indexed-{part}-{name}")
    return cases


def fabrication_packet(request: FabricationPacket):
    cad = pin_cad(request.source)
    draw_root, draw_index, draw_hash, drawing = input_bundle(
        request.drawings,
        "drawing_review",
        "drawing-report.json",
        cad.pin,
    )
    bom_root, bom_index, bom_hash, bill = input_bundle(
        request.bom, "bom_review", "bom.json", cad.pin
    )
    issues = packet_checks(drawing, draw_index, bill, cad, request.profile)
    combined = "revision_review" in (draw_index["status"], bom_index["status"])
    if combined:
        if draw_hash != bom_hash:
            raise ValueError("Select the same revision review for drawings and BOM")
        if attached := draw_index.get("machining_review"):
            part, handle = attached["part"], attached["handle"]
            if part in request.machining and request.machining[part] != handle:
                raise ValueError("Recheck the revision with the replacement machining plan")
            request = FabricationPacket.model_validate(
                request.model_dump()
                | {
                    "machining": {**request.machining, part: handle},
                    "required_machining": sorted(set(request.required_machining) | {part}),
                }
            )
        if draw_index.get("rejected") or set(draw_index["warnings"]) & {
            "MACHINING_NOT_RUN",
            "ASSEMBLY_CLEARANCE",
            "PROFILE_RULE_REMOVED",
            "DANGLING_CLEARANCE",
            "DANGLING_DRAWING",
            "PROFILE_WALL",
        }:
            issues.append({"id": "failed_revision_checks", "target": None, "severity": "blocking"})
        if "CHANGED_HOLE_PATTERN" in draw_index["warnings"]:
            issues.append({"id": "changed_hole_pattern", "target": None, "severity": "review"})
    output = outputs() / "v2"
    output.mkdir(parents=True, mode=0o700, exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        root = Path(temporary)
        if cad.record.get("metadata", {}).get("design_checks"):
            from .study import digest as design_digest

            report = json.loads(signed_bytes(draw_root, draw_index, "design-checks.json"))
            if (
                report["spec_sha256"] != design_digest(cad.record["metadata"]["design_checks"])
                or report["step_sha256"] != draw_index["sha256"]["assembly.step"]
            ):
                raise ValueError("Project requirements or STEP differ from the saved verification")
            if not report["passed"]:
                issues.append({"id": "design_check_failed", "target": None, "severity": "blocking"})
            copy_checked(draw_root, draw_index, "design-checks.json", root / "design-checks.json")
            if report["spec"].get("wiring"):
                for name in ("wired.step", "wiring.json", "wire-cut.csv", "wired.glb"):
                    if name in draw_index["sha256"]:
                        copy_checked(draw_root, draw_index, name, root / name)
                    elif report["passed"]:
                        raise ValueError("Missing saved harness artifact " + name)

        if combined:
            for report in ("revision-impact.json", "recheck-request.json", "fit.json"):
                if report in draw_index["sha256"]:
                    copy_checked(draw_root, draw_index, report, root / report)
        viewer = "assembly.glb" if "assembly.glb" in draw_index["sha256"] else "robot.glb"
        for name in (
            "assembly.step",
            "drawing.pdf",
            "drawing-report.json",
            "properties.json",
            viewer,
        ):
            copy_checked(draw_root, draw_index, name, root / name)
        for name, digest in drawing["geometry_files"].items():
            if draw_index["sha256"].get(name) != digest:
                raise ValueError(f"Drawing geometry digest changed: {name}")
        for part in sorted(row["id"] for row in bill["parts"]):
            name = f"part-{part}.step"
            copy_checked(draw_root, draw_index, name, root / name)
        for name in draw_index["sha256"]:
            if re.fullmatch(r"section-[0-9]+\.dxf", name):
                copy_checked(draw_root, draw_index, name, root / name)
        if bom_index["sha256"].get("assembly.step") != bill["assembly_step_sha256"]:
            raise ValueError("BOM geometry digest changed")
        for name in ("bom.json", "bom.csv", "make-list.csv", "order-list.csv", "stock-plan.csv"):
            copy_checked(bom_root, bom_index, name, root / name)
        if "provenance.json" in draw_index["sha256"]:
            copy_checked(draw_root, draw_index, "provenance.json", root / "provenance.json")
        write_archive(request.source, root / "project.mccad")
        inspect_dimensions(root, drawing)
        machining = collect_machining(request, cad.pin, root, issues, bill)
        evidence = collect_evidence(request, cad.pin, root, issues)
        records, claims = collect_records(
            request.evidence_records,
            request.required_records,
            cad.pin,
            draw_hash,
            bill,
            root,
            issues,
        )
        occurrences_by_part = {row["id"]: row["occurrences"] for row in bill["parts"]}
        for issue in issues:
            target = issue.get("target")
            if linked := occurrences_by_part.get(target):
                issue["occurrences"] = sorted(linked)
            elif target in cad.occurrences:
                issue["occurrences"] = [target]
        summary = {
            "state": "blocked"
            if any(row["severity"] == "blocking" for row in issues)
            else "review_required",
            "profile": request.profile,
            "blocking_count": sum(row["severity"] == "blocking" for row in issues),
            "exception_count": sum(row["severity"] == "review" for row in issues),
        }
        save(
            root,
            "shop-packet.json",
            {
                "version": "shop-packet.v1",
                "source": cad.pin,
                "summary": summary,
                "length_unit": "mm",
                "frame": "native CAD world for assembly STEP, part-local for part STEP and sections",
                "inputs": {"drawing_manifest_sha256": draw_hash, "bom_manifest_sha256": bom_hash},
                "issues": issues,
                "evidence": evidence,
                "required_evidence": sorted(request.required_evidence),
                "machining": machining,
                "required_machining": sorted(request.required_machining),
                **(
                    {"engineering_records": records, "evidence_claims": claims}
                    if records or claims
                    else {}
                ),
                "files": file_records(root, {path.name: sha(path) for path in root.iterdir()}),
            },
        )
        return publish_files(
            root,
            {
                "status": "shop_packet",
                "shop_release": summary,
                "revision": cad.pin["revision"],
                "branch": cad.pin["branch"],
                "project": cad.pin["project"],
                "solids": draw_index["solids"],
            },
        )
