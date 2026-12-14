"""Signed engineering records and release claims tied to exact CAD configurations."""

import json
import re
from decimal import Decimal
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs
from .assembly_edit import Handle, Instance
from .cad_evidence import CADSource, pin_cad
from .cad_ingest import EVIDENCE_UPLOAD_BYTES, UploadSource, upload_path
from .packages import publish_files, save, sha, verified_manifest
from .project_intent import Label, Name, Quantity, Requirement
from .revisions import Missing, Sha
from .sourcing_inputs import OfferDate, OfferURL, ProductKey
from .study import digest
from .team import CURRENT
from .validation import Strict

AnalysisKind = Literal["structural", "thermal", "motion"]
DocumentKind = Literal["datasheet", "quote", "certificate"]
Axis = Literal["x", "y", "z"]


class EvidenceScope(Strict):
    kind: Literal["assembly", "part", "occurrence"] = "assembly"
    id: Instance | None = None

    @model_validator(mode="after")
    def scoped_id(self):
        if (self.kind == "assembly") != (self.id is None):
            raise ValueError("Supply an ID for a part or occurrence scope")
        return self


class EvidenceAttachment(UploadSource):
    format: Literal["evidence"] = "evidence"
    size: int = Field(gt=0, le=EVIDENCE_UPLOAD_BYTES)
    label: Label
    extension: Literal["csv", "json", "pdf", "txt"]


class InspectionSelector(Strict):
    kind: Literal["inspection"]
    sheet: int = Field(ge=1, le=128)
    axis: Axis


class InspectionEvidence(InspectionSelector):
    drawing: Handle


class MeasurementSelector(Strict):
    kind: Literal["physical_measurement"]
    requirement: Name | None = None


class MeasurementEvidence(MeasurementSelector):
    origin: Literal["observed", "synthetic"]
    observed_on: OfferDate
    specimen: Label
    operator: Label
    instrument: Label
    calibration: Label
    procedure: Label
    reading: Quantity
    uncertainty: float = Field(gt=0, le=1e12)
    uncertainty_basis: Label
    attachments: list[EvidenceAttachment] = Field(min_length=1, max_length=4)


class VendorSelector(ProductKey):
    kind: Literal["vendor"]
    document: DocumentKind


class VendorEvidence(VendorSelector):
    observed_on: OfferDate
    issuer: Label
    reference: Label
    source_url: OfferURL | None = None
    attachments: list[EvidenceAttachment] = Field(min_length=1, max_length=4)


class SimulationEvidence(Strict):
    kind: Literal["simulation"]
    analysis: AnalysisKind
    result: Handle


class SimulationSelector(Strict):
    kind: Literal["simulation"]
    analysis: AnalysisKind
    case_sha256: Sha


Record = Annotated[
    InspectionEvidence | MeasurementEvidence | VendorEvidence | SimulationEvidence,
    Field(discriminator="kind"),
]
Selector = Annotated[
    InspectionSelector | MeasurementSelector | VendorSelector | SimulationSelector,
    Field(discriminator="kind"),
]


class AddEvidence(Strict):
    source: CADSource
    scope: EvidenceScope = Field(default_factory=EvidenceScope)
    title: Label
    record: Record


class ReadEvidence(Strict):
    handle: Handle
    record_id: Sha | None = None


class RequiredEvidence(Strict):
    id: Name
    scope: EvidenceScope = Field(default_factory=EvidenceScope)
    selector: Selector

    @model_validator(mode="after")
    def criterion(self):
        if isinstance(self.selector, MeasurementSelector) and self.selector.requirement is None:
            raise ValueError(
                "Required physical evidence needs a pinned quantitative requirement ID"
            )
        return self


def selector_data(selector):
    data = selector.model_dump()
    if isinstance(selector, VendorSelector):
        data["sku"] = selector.sku.upper()
    return data


def attach_uploads(attachments, root):
    copied = []
    for index, item in enumerate(attachments, 1):
        source = upload_path(item) / "source.evidence"
        name = f"upload-{index}.{item.extension}"
        if not source.is_file():
            raise Missing("Complete each evidence upload before adding the record")
        if source.stat().st_size != item.size:
            raise ValueError("Registered evidence length changed")
        copyfile(source, root / name)
        if sha(root / name) != item.sha256:
            raise ValueError("Registered evidence digest changed")
        copied.append(
            {"file": name, "label": item.label, "sha256": item.sha256, "bytes": item.size}
        )
    return copied


def measurement(record, cad):
    if record.requirement is None:
        return {"status": "recorded", "basis": "No acceptance criterion was selected"}
    raw = (cad.record or {}).get("metadata", {}).get("requirements", {}).get(record.requirement)
    criteria = Requirement.model_validate(raw) if raw is not None else None
    if criteria is None or criteria.target is None:
        raise ValueError("The pinned revision has no matching quantitative requirement")
    if record.reading.unit != criteria.target.unit:
        raise ValueError("Use the units of the pinned requirement for the measurement")
    nominal = Decimal(str(criteria.target.value))
    allowed_margin = Decimal(str(criteria.tolerance.value)) if criteria.tolerance else Decimal(0)
    lo = None if criteria.comparison == "at_most" else nominal - allowed_margin
    hi = None if criteria.comparison == "at_least" else nominal + allowed_margin
    reading, uncertainty = Decimal(str(record.reading.value)), Decimal(str(record.uncertainty))
    lower, upper = reading - uncertainty, reading + uncertainty
    within = (lo is None or lower >= lo) and (hi is None or upper <= hi)
    disjoint = (lo is not None and upper < lo) or (hi is not None and lower > hi)
    return {
        "status": "synthetic"
        if record.origin == "synthetic"
        else ("within_limits" if within else "outside_limits" if disjoint else "indeterminate"),
        "numeric_result": "within_limits"
        if within
        else "outside_limits"
        if disjoint
        else "indeterminate",
        "decision_rule": "The full submitted uncertainty interval must lie within the pinned limits",
        "requirement": record.requirement,
        "criteria": criteria.model_dump(),
        "unit": record.reading.unit,
        "acceptance_bounds": [
            float(lo) if lo is not None else None,
            float(hi) if hi is not None else None,
        ],
        "measurement_interval": [float(lower), float(upper)],
    }


def copy_basis(root, origin, index, raw_manifest, names):
    from .delivery import copy_checked

    for name in names:
        copy_checked(origin, index, name, root / name)
    (root / "basis-manifest.json").write_bytes(raw_manifest)


def pinned_basis(handle, status, name, pin):
    from .delivery import signed_bytes

    origin, index, raw, fingerprint = verified_manifest(handle)
    if status is not None and index.get("status") != status:
        raise ValueError(f"Select a signed {status} result")
    report = json.loads(signed_bytes(origin, index, name))
    if report.get("source") != pin:
        raise ValueError("Evidence result references a different project, branch or revision")
    return origin, index, raw, fingerprint, report


def inspection_record(record, scope, pin, root):
    origin, index, raw, fingerprint, report = pinned_basis(
        record.drawing, "drawing_review", "drawing-report.json", pin
    )
    frame = "assembly" if scope.kind == "assembly" else "part"
    if scope.kind != ("occurrence" if pin["kind"] == "exchange" else "part") and frame == "part":
        raise ValueError(
            "Use part scope for native drawings and occurrence scope for STEP drawings"
        )
    sheet = next((row for row in report["sheets"] if row["sheet"] == record.sheet), None)
    if sheet is None or sheet["frame"] != frame or sheet["target"] != (scope.id or "assembly"):
        raise ValueError("The selected drawing sheet does not cover this evidence scope")
    check = next((row for row in sheet["span_checks"] if row["axis"] == record.axis), None)
    if check is None:
        raise ValueError("The selected drawing sheet has no matching span check")
    copy_basis(root, origin, index, raw, ("drawing-report.json", "drawing.pdf"))
    return (
        selector_data(InspectionSelector(kind=record.kind, sheet=record.sheet, axis=record.axis)),
        {"status": "passed" if check["passed"] else "failed", "dimension_check": check},
        {"type": "exact_step_inspection", "manifest_sha256": fingerprint},
    )


SIMULATION_REPORTS = {
    "structural": (
        "structural_review",
        "analysis-case.json",
        "analysis-result.json",
        "structural",
        "within_limits",
    ),
    "thermal": (
        "thermal_review",
        "analysis-case.json",
        "thermal-result.json",
        "thermal",
        "within_limits",
    ),
    "motion": (None, "motion-case.json", "motion.json", "native_motion", "clear"),
}


def simulation_record(record, scope, pin, root):
    status, case, result, summary, accepted = SIMULATION_REPORTS[record.analysis]
    origin, index, raw, fingerprint, report = pinned_basis(record.result, status, case, pin)
    outcome = index.get(summary)
    if not isinstance(outcome, dict) or not outcome.get("status"):
        raise ValueError("The signed artifact has no supported analysis result")
    if record.analysis in ("structural", "thermal") and (
        scope.kind != "occurrence" or scope.id != report["occurrence"]
    ):
        raise ValueError(f"{record.analysis.capitalize()} evidence covers its analyzed occurrence")
    if record.analysis == "motion" and scope.kind != "assembly":
        raise ValueError("Motion evidence uses assembly scope and the recorded checked pairs")
    names = [case, result]
    names.extend(
        name
        for name in (
            "analysis-part.step",
            "assembly.step",
            "source.json",
            "plan.json",
            "motion.xml",
            "poses.json",
            "motion-frames.json",
            "motion-end.step",
            "motion-witness.step",
            "provenance.json",
        )
        if name in index["sha256"]
    )
    if record.analysis == "structural":
        names.extend(
            name
            for name in index["sha256"]
            if re.fullmatch(
                r"(coarse|fine)\.msh|fields-(coarse|fine)\.npz|"
                r"field-[a-z0-9_]+\.vtu|view-[a-z0-9_]+-(stress|displacement)\.glb",
                name,
            )
        )
    elif record.analysis == "thermal":
        names.extend(
            (
                "coarse.msh",
                "fine.msh",
                "thermal-coarse.npz",
                "thermal-fine.npz",
                "thermal-field.vtu",
                "thermal-view.glb",
            )
        )
    copy_basis(root, origin, index, raw, names)
    selector = SimulationSelector(
        kind="simulation", analysis=record.analysis, case_sha256=index["sha256"][case]
    )
    return (
        selector_data(selector),
        {
            "status": "passed" if outcome["status"] == accepted else "failed",
            "case_summary": outcome,
        },
        {"type": "signed_solver_result", "manifest_sha256": fingerprint},
    )


def add_evidence(request: AddEvidence):
    from .delivery import file_records, signed_bytes

    cad = pin_cad(request.source)
    scope = request.scope
    if (scope.kind == "part" and scope.id not in cad.parts) or (
        scope.kind == "occurrence" and scope.id not in cad.occurrences
    ):
        raise ValueError("The pinned configuration does not contain the evidence target")
    if cad.directory is not None:
        check = json.loads(signed_bytes(cad.directory, cad.manifest, "reopened.json"))
        if (
            check["sha256"] != cad.pin["step_sha256"]
            or sha(cad.directory / "assembly.step") != check["sha256"]
        ):
            raise ValueError("The exchange evidence configuration has changed")
    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, exist_ok=True, parents=True)
    actor = CURRENT.get()
    record = request.record
    with TemporaryDirectory(dir=directory) as temporary:
        root = Path(temporary)
        if isinstance(record, InspectionEvidence):
            selector, assessment, basis = inspection_record(record, scope, cad.pin, root)
        elif isinstance(record, SimulationEvidence):
            selector, assessment, basis = simulation_record(record, scope, cad.pin, root)
        else:
            attachments = attach_uploads(record.attachments, root)
            details = record.model_dump(mode="json", exclude={"attachments"})
            if isinstance(record, MeasurementEvidence):
                selector = selector_data(
                    MeasurementSelector(kind=record.kind, requirement=record.requirement)
                )
                assessment = measurement(record, cad)
                basis = {
                    "type": "submitted_measurement",
                    "details": details,
                    "attachments": attachments,
                }
            else:
                selector = selector_data(
                    VendorSelector(
                        kind=record.kind,
                        vendor=record.vendor,
                        sku=record.sku,
                        document=record.document,
                    )
                )
                assessment = {"status": "documented"}
                basis = {
                    "type": "submitted_vendor_record",
                    "details": details,
                    "attachments": attachments,
                }
        metadata = {
            "version": "mccad.evidence.v1",
            "title": request.title,
            "source": cad.pin,
            "scope": scope.model_dump(),
            "selector": selector,
            "submitter": {"member": actor.member, "role": actor.role}
            if actor
            else {"workspace": "local"},
            "assessment": assessment,
            "basis": basis,
            "files": file_records(root, {item.name: sha(item) for item in root.iterdir()}),
        }
        identifier = digest(metadata)
        document = metadata | {"id": identifier}
        save(root, "evidence.json", document)
        published = publish_files(
            root,
            {"status": "engineering_evidence", "source": cad.pin, "record_id": identifier},
            run=identifier[:32],
        )
    return published | {"record": document}


def read_evidence(request: ReadEvidence):
    from .delivery import signed_bytes, verify_files
    from .release import open_link

    root, manifest, _, fingerprint = verified_manifest(request.handle)
    status = manifest.get("status")
    if status == "engineering_evidence":
        verify_files(root, manifest)
        document = json.loads(signed_bytes(root, manifest, "evidence.json"))
        if request.record_id is not None and document["id"] != request.record_id:
            raise Missing("Evidence record ID does not match")
        return {"record": document, "manifest_sha256": fingerprint}
    if status == "release_preflight":
        preflight = json.loads(signed_bytes(root, manifest, "release-preflight.json"))
        root, manifest, _, _ = open_link(preflight["challenge"]["packet_manifest"])
    elif status not in {"shop_packet", "shop_release"}:
        raise ValueError("Use an evidence, shop packet, preflight or published release handle")
    packet = json.loads(signed_bytes(root, manifest, "shop-packet.json"))
    records = packet.get("engineering_records", [])
    result = {
        "status": status,
        "source": packet["source"],
        "manifest_sha256": fingerprint,
        "claims": packet.get("evidence_claims", []),
        "records": records,
    }
    if request.record_id is None:
        return result
    selected = next((row for row in records if row["id"] == request.record_id), None)
    if selected is None:
        raise Missing("This packet does not contain the requested evidence record")
    verify_files(
        root,
        {"sha256": {name: manifest["sha256"][name] for name in selected["files"].values()}},
    )
    document = json.loads(signed_bytes(root, manifest, selected["files"]["evidence.json"]))
    return result | {"record": document, "packet_files": selected["files"]}


def assess_record(record, drawings_hash, bill, issues):
    selector = record["selector"]
    kind, state = selector["kind"], record["assessment"]["status"]
    target = record["id"]

    def block(reason):
        issues.append({"id": reason, "target": target, "severity": "blocking"})
        return "blocked"

    if kind == "inspection" and record["basis"]["manifest_sha256"] != drawings_hash:
        return block("inspection_uses_different_drawing")
    if kind == "vendor":
        order = next(
            (
                row
                for row in bill["orders"]
                if selector["vendor"] == row["vendor"] and selector["sku"] == row["sku"]
            ),
            None,
        )
        if order is None:
            return block("vendor_document_outside_bom")
        scope = record["scope"]
        if scope["kind"] != "assembly":
            part = next(
                (
                    row
                    for row in bill["parts"]
                    if (
                        scope["id"] in row["occurrences"]
                        if scope["kind"] == "occurrence"
                        else scope["id"] == row["id"]
                    )
                ),
                None,
            )
            if part is None or not any(
                (row["purpose"], row["ref"])
                in {("part", part["id"]), ("stock", part.get("stock_pool"))}
                for row in order["inputs"]
            ):
                return block("vendor_document_outside_part_scope")
        issues.append({"id": "review_vendor_document", "target": target, "severity": "review"})
        return "review_required"
    if state in {"synthetic", "recorded"}:
        return "context"
    if kind == "physical_measurement" and state == "within_limits":
        issues.append({"id": "review_physical_measurement", "target": target, "severity": "review"})
        return "review_required"
    if state != "passed":
        return block("engineering_record_" + state)
    return "passed"


def collect_records(handles, requirements, pin, drawing_hash, bill, destination, issues):
    from .delivery import copy_checked, signed_bytes

    records = []
    seen = set()
    for handle in handles:
        root, manifest, _, fingerprint = verified_manifest(handle)
        if manifest.get("status") != "engineering_evidence":
            raise ValueError("Attach signed engineering evidence records")
        record = json.loads(signed_bytes(root, manifest, "evidence.json"))
        if record["source"] != pin:
            raise ValueError("Evidence record references a different project, branch or revision")
        identifier = record["id"]
        if identifier in seen:
            raise ValueError("Attach each evidence record only once")
        seen.add(identifier)
        prefix = f"ev-{len(records) + 1:02d}"
        names = {name: f"{prefix}-{name}" for name in manifest["sha256"]}
        for original, output in names.items():
            copy_checked(root, manifest, original, destination / output)
        records.append(
            {
                "id": identifier,
                "title": record["title"],
                "scope": record["scope"],
                "selector": record["selector"],
                "assessment": record["assessment"]["status"],
                "disposition": assess_record(record, drawing_hash, bill, issues),
                "manifest_sha256": fingerprint,
                "files": names,
            }
        )
    claims = []
    for requirement in requirements:
        selector = selector_data(requirement.selector)
        scope = requirement.scope.model_dump()
        matches = [row for row in records if row["scope"] == scope and row["selector"] == selector]
        qualifying = [row for row in matches if row["disposition"] != "context"]
        satisfies = bool(qualifying) and all(
            row["disposition"] in {"passed", "review_required"} for row in qualifying
        )
        claims.append(
            {
                "id": requirement.id,
                "scope": scope,
                "selector": selector,
                "satisfied": satisfies,
                "records": [row["id"] for row in matches],
                "qualifying_records": [row["id"] for row in qualifying],
            }
        )
        if not satisfies:
            issues.append(
                {
                    "id": "required_evidence_record_unresolved",
                    "target": requirement.id,
                    "severity": "blocking",
                }
            )
    return records, claims
