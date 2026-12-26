"""Shared design brief, concept review, and evidence links for an Outpace project."""

import base64
import hashlib
import io
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image
from pydantic import Field, model_validator

from .api import outputs
from .assembly_edit import Handle
from .delivery import signed_bytes
from .packages import verified_manifest
from .project_intent import Name
from .reference_limits import MAX_ATTACHMENT
from .revisions import Branch, Conflict, Missing, Project, Sha
from .use_scene import UseScene
from .validation import Strict

MAX_FILES = 8
TEXT_LIMIT = 8_000
LINE = Annotated[str, Field(min_length=1, max_length=420)]
DETAIL = Annotated[str, Field(min_length=1, max_length=1_600)]
FileID = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
FORMATS = {".txt", ".md", ".pdf", ".docx", ".png", ".jpg", ".jpeg"}


class WorkflowProject(Strict):
    project: Project
    branch: Branch = "main"


class WorkflowNotes(WorkflowProject):
    notes: str = Field(max_length=16_000)
    expected_version: int = Field(ge=0)


class AttachmentName(WorkflowProject):
    first_page: int = Field(
        default=1,
        ge=1,
        le=99999,
        description="Printed number of page one for a section extracted from a larger document.",
    )
    filename: str = Field(min_length=1, max_length=180)

    @model_validator(mode="after")
    def valid_filename(self):
        if Path(self.filename).suffix.lower() not in FORMATS or re.search(
            r"[/\\\x00-\x1f]", self.filename
        ):
            raise ValueError("Upload a PDF, DOCX, plain text, Markdown, PNG, or JPEG file")
        return self


class AttachmentUpload(AttachmentName):
    content: str = Field(min_length=1, max_length=(MAX_ATTACHMENT + 2) // 3 * 4)


class RegisteredReference(AttachmentName):
    sha256: Sha
    size: int = Field(gt=0, le=MAX_ATTACHMENT)


def workflow_attach_registered(request: RegisteredReference) -> dict[str, object]:
    """Attach a verified reference uploaded via artifact_register as evidence. Resume at received offset after interruption."""
    from .cad_ingest import UploadSource, upload_path

    ref = UploadSource(format="evidence", size=request.size, sha256=request.sha256)
    path = upload_path(ref) / "source.evidence"
    if not path.is_file() or path.stat().st_size != ref.size:
        raise Missing("Finish uploading the reference first")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != ref.sha256:
        raise Conflict("Reference content changed")
    return upload_attachment(request, data)


class AttachmentRead(WorkflowProject):
    id: FileID
    offset: int = Field(default=0, ge=0, le=MAX_ATTACHMENT)
    limit: int = Field(default=65536, gt=0, le=262144)


class AttachmentRemove(WorkflowProject):
    id: FileID


class WorkflowRequirement(Strict):
    statement: LINE
    acceptance: LINE
    source: LINE


class Manufacture(Strict):
    part: LINE
    material: LINE
    process: LINE
    operations: list[LINE] = Field(min_length=1, max_length=10)
    inspection: LINE


class Failure(Strict):
    mode: LINE
    effect: LINE
    mitigation: LINE
    validation: LINE
    consequence: Literal["low", "medium", "high"]


Principle = Literal["lever", "rotation", "slide", "clamp", "flow", "layers", "other"]


class ConceptDiagram(Strict):
    """One constraint, the physical change and the consequence to test."""

    constraint: Annotated[str, Field(min_length=1, max_length=140)]
    action: Annotated[str, Field(min_length=1, max_length=140)]
    test: Annotated[str, Field(min_length=1, max_length=140)]
    principle: Principle
    view: UseScene | None = Field(default=None, exclude_if=lambda v: v is None)


class Concept(Strict):
    diagram: ConceptDiagram | None = Field(default=None, exclude_if=lambda value: value is None)
    id: Name
    name: LINE
    approach: DETAIL
    load_path: LINE
    benefits: list[LINE] = Field(max_length=6)
    tradeoffs: list[LINE] = Field(max_length=6)
    manufacturing: list[Manufacture] = Field(min_length=1, max_length=10)
    failures: list[Failure] = Field(min_length=1, max_length=12)
    release_blockers: list[LINE] = Field(max_length=12)


class WorkflowReview(Strict):
    summary: DETAIL
    requirements: list[WorkflowRequirement] = Field(min_length=1, max_length=24)
    concepts: list[Concept] = Field(min_length=1, max_length=6)
    questions: list[LINE] = Field(max_length=16)

    @model_validator(mode="after")
    def unique_concepts(self):
        if len({item.id for item in self.concepts}) != len(self.concepts):
            raise ValueError("Give each concept a unique ID")
        return self


class WorkflowReviewWrite(WorkflowProject):
    expected_version: int = Field(ge=0)
    review: WorkflowReview


class WorkflowEvidence(WorkflowProject):
    concept: Name
    handle: Handle


class SketchMark(Strict):
    """One schematic element. Coordinates are percentages of a 300 by 164 canvas, origin top left."""

    shape: Literal["box", "ellipse", "line", "arrow"]
    xyxy: list[Annotated[int, Field(ge=0, le=100)]] = Field(
        min_length=4,
        max_length=4,
        description="Opposite corners or endpoints as [x1,y1,x2,y2].",
    )
    tone: Literal["interface", "part", "action"] = "part"
    label: str = Field(default="", max_length=22)


class DesignDecision(Strict):
    concept_ids: list[Name] | None = Field(
        default=None,
        min_length=2,
        max_length=2,
        exclude_if=lambda v: v is None,
        description="Only for a choice between concepts in Options. IDs in answer order, suggestion first.",
    )
    prompt: Annotated[str, Field(min_length=1, max_length=280)]
    suggestion: Annotated[str, Field(min_length=1, max_length=280)]
    alternatives: list[Annotated[str, Field(min_length=1, max_length=280)]] = Field(
        default_factory=list, max_length=1
    )

    views: list[UseScene] | None = Field(
        default=None, min_length=1, max_length=2, exclude_if=lambda v: v is None
    )
    principles: list[Principle] | None = Field(
        default=None,
        min_length=1,
        max_length=2,
        exclude_if=lambda value: value is None,
        description="Optional sketch for each choice, suggestion first. Use other when none applies.",
    )

    diagrams: list[Annotated[list[SketchMark], Field(min_length=1, max_length=14)]] | None = Field(
        default=None,
        min_length=1,
        max_length=2,
        exclude_if=lambda value: value is None,
        description="Optional distinct conceptual views, suggestion first. Group marks by choice. Never use a sketch as measurement evidence.",
    )

    @model_validator(mode="after")
    def check_principles(self):
        if self.concept_ids is not None and (
            len(set(self.concept_ids)) != 2 or len(self.alternatives) != 1
        ):
            raise ValueError("Provide two distinct concept IDs and two choices")
        if self.views is not None and len(self.views) != 1 + len(self.alternatives):
            raise ValueError("Give one use view per choice")
        if self.principles is not None and len(self.principles) != 1 + len(self.alternatives):
            raise ValueError("Give one sketch principle per choice")
        if self.diagrams is not None and len(self.diagrams) != 1 + len(self.alternatives):
            raise ValueError("Give one diagram per choice")
        return self


class WorkflowDecision(WorkflowProject):
    question: DesignDecision | None = None
    draft: Handle | None = None
    expected_prompt: str | None = Field(default=None, max_length=280)
    answer: str | None = Field(default=None, min_length=1, max_length=2800)


def workflow_decision(request, *, planning_version=None):
    # Only the scoped chat tool can request an early choice. Public draft
    # questions still require a signed preview, as do questions on existing CAD.
    if planning_version is not None:
        if request.question is None or request.draft or request.answer or request.expected_prompt:
            raise ValueError("Use one open question on the current brief")
    elif request.question is not None:
        if request.draft is None or request.answer is not None:
            raise ValueError("Provide a CAD draft and one question")
        _, manifest, _, _ = verified_manifest(request.draft)
        if (manifest.get("project"), manifest.get("branch", "main")) != (
            request.project,
            request.branch,
        ) or not manifest.get("solids"):
            raise ValueError("Use a CAD draft from the same project and branch")
    elif not request.expected_prompt or not request.answer:
        raise ValueError("Supply the current question and the user's answer")
    with store(request, write=True) as state:
        if planning_version is not None and (
            state["version"] != planning_version or state.get("review") or state.get("evidence")
        ):
            raise Conflict("Read the current brief again or attach a draft for an existing design")
        current = state.get("decision")
        prompt = current["prompt"] if current else None
        if prompt != request.expected_prompt:
            raise ValueError("The current design question changed")
        if request.question is None:
            state.setdefault("decision_answers", []).append(
                {"prompt": prompt, "answer": request.answer}
            )
            log_step(state, "decision", prompt, request.answer)
        else:
            log_step(state, "question", request.question.prompt, request.question.suggestion)
        state["decision"] = request.question.model_dump() if request.question else None
        if planning_version is not None:
            state["planning_question"] = True
        else:
            state.pop("planning_question", None)
        state["version"] += 1
        return state


class WorkflowFocus(WorkflowProject):
    concept: Name | None = Field(default=None, exclude_if=lambda value: value is None)
    review_version: int | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)
    panel: Literal[
        "brief",
        "environment",
        "options",
        "checks",
        "electrical",
        "parts",
        "files",
        "history",
        "simulate",
        "testing",
        "purchasing",
        "assembly",
        "make",
        "library",
        "design",
        "exports",
    ]


def workflow_focus(request):
    from .viewer import enqueue

    if request.concept is not None or request.review_version is not None:
        if request.panel != "design" or not request.concept or request.review_version is None:
            raise ValueError("Selecting an option requires design, concept and review_version")
        state = workflow_read(WorkflowProject(project=request.project, branch=request.branch))
        if (
            state["review_version"] != request.review_version
            or state["brief_version"] != state["review_brief_version"]
            or not any(
                c["id"] == request.concept for c in (state["review"] or {}).get("concepts", [])
            )
        ):
            raise ValueError("Choose a concept from the current project review")
    return enqueue("workflow", **request.model_dump())


class WorkflowActivity(WorkflowProject):
    id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
    text: str = Field(min_length=1, max_length=2000)
    kind: Literal["request", "agent"] = "agent"
    section: (
        Literal["brief", "options", "checks", "electrical", "parts", "files", "history"] | None
    ) = None
    handle: Handle | None = None


def workflow_activity(request):
    run = None
    if request.handle:
        root, manifest, _, _ = verified_manifest(request.handle)
        provenance = (
            json.loads(signed_bytes(root, manifest, "provenance.json"))
            if "provenance.json" in manifest["sha256"]
            else {}
        )
        if (
            manifest.get("project") or provenance.get("project"),
            manifest.get("branch", "main"),
        ) != (request.project, request.branch):
            raise ValueError("Activity evidence belongs to a different project or branch")
        run = manifest["run"]
    line = request.model_dump(exclude={"project", "branch", "handle"}) | {"run": run}
    with store(request, write=True) as state:
        activity = state.get("activity", [])
        current = next((event for event in activity if event["id"] == request.id), None)
        if current is not None and {k: v for k, v in current.items() if k != "recorded_at"} != line:
            raise ValueError("That activity ID already describes a different event")
        if current is None:
            state["activity"] = activity + [line | {"recorded_at": time.time()}]
            state["version"] += 1
        return state


def empty(request):
    return {
        "project": request.project,
        "branch": request.branch,
        "version": 0,
        "brief_version": 0,
        "notes": "",
        "attachments": [],
        "review": None,
        "review_brief_version": None,
        "review_version": None,
        "evidence": {},
        "decision": None,
        "decision_answers": [],
        "activity": [],
    }


@contextmanager
def store(request, write=False):
    root = outputs()
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "workflows.sqlite", timeout=10)
    try:
        db.execute(
            """CREATE TABLE IF NOT EXISTS workflow (
            project TEXT NOT NULL, branch TEXT NOT NULL, body TEXT NOT NULL,
            PRIMARY KEY (project, branch))"""
        )
        with db:
            if write:
                db.execute("BEGIN IMMEDIATE")
            key = (request.project, request.branch)
            row = db.execute(
                "SELECT body FROM workflow WHERE project=? AND branch=?", key
            ).fetchone()
            state = json.loads(row[0]) if row else empty(request)
            yield state
            if write:
                db.execute(
                    """INSERT INTO workflow VALUES (?,?,?)
                    ON CONFLICT(project, branch) DO UPDATE SET body=excluded.body""",
                    (*key, json.dumps(state, ensure_ascii=False, allow_nan=False)),
                )
    finally:
        db.close()


def workflow_read(request):
    with store(request) as state:
        return state


def require_version(state, version):
    if state["version"] != version:
        raise Conflict("The workflow changed. Reload it before saving.")


def log_step(state, kind, title, detail=None):
    state.setdefault("steps", []).append(
        {
            "id": "workflow:" + uuid4().hex,
            "kind": kind,
            "title": title,
            "detail": detail,
            "recorded_at": time.time(),
        }
    )


def change_brief(state):
    state["version"] += 1
    state["brief_version"] += 1


def workflow_save_notes(request):
    with store(request, write=True) as state:
        require_version(state, request.expected_version)
        if state["notes"] != request.notes:
            state["notes"] = request.notes
            change_brief(state)
            log_step(state, "brief", "Project brief updated", request.notes)
        return state


def media(filename, data, pdf_pages=None, pdf_info=None):
    suffix = Path(filename).suffix.lower()
    truncated = False
    if suffix in {".png", ".jpg", ".jpeg"}:
        mime = "image/png" if suffix == ".png" else "image/jpeg"
        try:
            with Image.open(io.BytesIO(data), formats=[mime.split("/")[1].upper()]) as photo:
                if photo.width * photo.height > 30_000_000:
                    raise ValueError("Use an image under 30 megapixels")
                photo.verify()
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError("The picture is not a supported PNG or JPEG") from error
        return mime, None, photo.size, False
    if suffix == ".pdf":
        from .project_pdf import extract_pages

        pages = extract_pages(data, pdf_info)
        if pdf_pages is not None:
            pdf_pages.extend(pages)
        text = "\n".join(pages).strip()
        return "application/pdf", text[:TEXT_LIMIT], None, len(text) > TEXT_LIMIT
    try:
        if suffix == ".docx":
            with ZipFile(io.BytesIO(data)) as doc:
                entry = doc.getinfo("word/document.xml")
                if entry.file_size > 2_000_000:
                    raise ValueError("The DOCX document body exceeds the extraction limit")
                xml = doc.read(entry)
            if b"<!DOCTYPE" in xml:
                raise ValueError("The DOCX document has an unsupported document type")
            paragraphs = ElementTree.fromstring(xml).iter(
                "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"
            )
            text = "\n".join(
                "".join(item.text or "" for item in paragraph.iter() if item.tag.endswith("}t"))
                for paragraph in paragraphs
            )
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            text = data.decode("utf-8-sig")
            mime = "text/markdown" if suffix == ".md" else "text/plain"
    except Exception as error:
        raise ValueError(f"Could not extract text from {filename}") from error
    text = text.strip()
    return mime, text[:TEXT_LIMIT], None, truncated or len(text) > TEXT_LIMIT


def blob(attachment):
    return outputs() / "workflow-files" / (attachment["id"] + attachment["extension"])


def upload_attachment(request, data):
    if not data or len(data) > MAX_ATTACHMENT:
        raise ValueError("Use an attachment between 1 byte and 64 MiB")
    pages = []
    pdf_info = {}
    mime, text, size, truncated = media(request.filename, data, pages, pdf_info)
    digest = hashlib.sha256(data).hexdigest()
    attachment = {
        "id": digest,
        "filename": request.filename,
        "media_type": mime,
        "bytes": len(data),
        "extension": Path(request.filename).suffix.lower(),
        "text": text,
        "image_size": size,
        "truncated": truncated,
    }
    with store(request, write=True) as state:
        existing = next((item for item in state["attachments"] if item["id"] == digest), None)
        if (
            existing
            and existing.get("first_page", 1) == request.first_page
            and (
                not pages
                or (
                    existing.get("ocr_pages") is not None
                    and not existing.get("unavailable_pages")
                    and not existing.get("unreadable_pages")
                )
            )
        ):
            return state
        if not existing and len(state["attachments"]) >= MAX_FILES:
            raise ValueError("A brief can contain up to eight attachments")
        file = blob(attachment)
        file.parent.mkdir(mode=0o700, exist_ok=True)
        tmp = file.with_suffix("." + uuid4().hex + ".tmp")
        try:
            tmp.write_bytes(data)
            tmp.replace(file)
        finally:
            tmp.unlink(missing_ok=True)
        if pages:
            from .project_pdf import cache_pages

            attachment.update(
                **pdf_info,
                pages=len(pages),
                first_page=request.first_page,
                no_text_pages=[i for i, t in enumerate(pages, 1) if not t],
                index_sha256=cache_pages(file, pages),
            )
        if existing:
            existing.update(attachment)
        else:
            state["attachments"].append(attachment)
        change_brief(state)
        log_step(state, "brief", "Reference attached", request.filename)
        return state


def workflow_attach(request):
    try:
        data = base64.b64decode(request.content, validate=True)
    except ValueError as error:
        raise ValueError("Attachment content must be base64") from error
    return upload_attachment(request, data)


def workflow_attachment_read(request):
    with store(request) as state:
        attachment = next((row for row in state["attachments"] if row["id"] == request.id), None)
    if attachment is None:
        raise Missing("No matching attachment on this project")
    data = blob(attachment).read_bytes()
    if hashlib.sha256(data).hexdigest() != attachment["id"]:
        raise Conflict("The attachment bytes changed")
    fragment = data[request.offset : request.offset + request.limit]
    end = request.offset + len(fragment)
    return {
        "base64": base64.b64encode(fragment).decode(),
        "offset": request.offset,
        "next_offset": end if end < len(data) else None,
        "sha256": attachment["id"],
        "media_type": attachment["media_type"],
    }


def workflow_attachment_remove(request):
    with store(request, write=True) as state:
        kept = [item for item in state["attachments"] if item["id"] != request.id]
        if kept != state["attachments"]:
            removed = next(item for item in state["attachments"] if item["id"] == request.id)
            state["attachments"] = kept
            change_brief(state)
            log_step(state, "brief", "Reference removed", removed["filename"])
        return state


def workflow_save_review(request, *, finish_intake=False):
    with store(request, write=True) as state:
        require_version(state, request.expected_version)
        if finish_intake:
            if state.get("review") or state.get("evidence"):
                raise Conflict("A comparison already exists. Open Options.")
            pair = request.review.concepts
            if len(pair) != 2 or any(not c.diagram for c in pair):
                raise ValueError("Save two distinct concepts, each with a diagram")
            if (
                pair[0].name.casefold() == pair[1].name.casefold()
                or pair[0].diagram == pair[1].diagram
            ):
                raise ValueError("Show two different approaches with distinct names and diagrams")
            # Defer only an early question. Never answer for the user or clear a signed CAD gate.
            if state.get("decision") and state.pop("planning_question", False):
                prompt = state["decision"]["prompt"]
                log_step(state, "deferred", prompt, "Compared concepts without choosing an answer.")
                state["decision"] = None
        state["review"] = request.review.model_dump()
        state["review_brief_version"] = state["brief_version"]
        state["version"] += 1
        state["review_version"] = state["version"]
        log_step(state, "brief", "Engineering review updated", request.review.summary)
        return state


def workflow_link_evidence(request):
    _, manifest, _, _ = verified_manifest(request.handle)
    if (manifest.get("project"), manifest.get("branch", "main")) != (
        request.project,
        request.branch,
    ) or manifest.get("status") not in ("preview", "exploratory"):
        raise ValueError("Use a signed CAD preview or export from this project and branch")
    with store(request, write=True) as state:
        concepts = (state["review"] or {}).get("concepts", [])
        if request.concept not in {item["id"] for item in concepts}:
            raise Missing("The workflow has no concept with this ID")
        evidence = {
            key: manifest[key]
            for key in (
                "run",
                "revision",
                "status",
                "solids",
                "interference_count",
                "brief_checks",
                "sha256",
            )
            if key in manifest
        }
        state["evidence"][request.concept] = evidence | {
            "handle": request.handle,
            "review_version": state.get("review_version"),
        }
        return state


def review_inputs(request):
    state = workflow_read(request)
    images = []
    sources = []
    for item in state["attachments"]:
        attachment = {key: item[key] for key in ("filename", "media_type", "text", "truncated")}
        if item["media_type"] == "application/pdf":
            attachment.update(
                id=item["id"],
                pages=item.get("pages"),
                no_text_pages=item.get("no_text_pages", []),
                ocr_pages=item.get("ocr_pages", []),
                blank_pages=item.get("blank_pages", []),
            )
        if item["image_size"]:
            file = blob(item)
            if hashlib.sha256(file.read_bytes()).hexdigest() != item["id"]:
                raise Conflict("The brief picture changed")
            images.append(file)
            attachment["image_index"] = len(images)
        sources.append(attachment)
    return {"version": state["version"], "notes": state["notes"], "sources": sources}, images


def workflow_analyze(request):
    """Use the local ChatGPT sign-in and the same scoped tool as the Mac brief tab."""
    import os
    import subprocess
    import sys
    from uuid import uuid4

    turn = uuid4().hex
    before = workflow_read(request)
    payload = {
        "action": "prompt",
        "turn": turn,
        "provider": "codex",
        "workflow_review": True,
        "context": request.model_dump(),
        "text": "Structure the saved project brief and compare the proposed approaches.",
    }
    command = [sys.executable, "-m", "mccad.desktop_chat"]
    if executable := os.environ.get("MCCAD_EXECUTABLE"):
        command.append(executable)
    result = subprocess.run(
        command,
        check=False,
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=330,
        env=dict(os.environ) | {"MCCAD_OUT": str(outputs())},
    )
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    if result.returncode or not any(row.get("event") == "workflow_review" for row in rows):
        detail = next(
            (row["text"] for row in rows if row.get("event") == "error"),
            "The model did not save a structured brief review",
        )
        raise ValueError(detail)
    after = workflow_read(request)
    if after["version"] <= before["version"]:
        raise Conflict("The structured brief review was not saved")
    return after
