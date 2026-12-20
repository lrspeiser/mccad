"""Read original chat artifacts and export an offline, read-only review."""

import hashlib
import json
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import Field

from .api import outputs
from .chat_iterations import ChatPreview, Token, project_chat_preview
from .delivery import signed_bytes
from .design_review import local_handle
from .design_workflow import FileID, WorkflowProject, blob, workflow_read
from .make_guide import GuideTarget, snapshot
from .packages import Artifact, artifact, publish_files, verified_manifest
from .project_chat import ProjectChatRead, saved_project_chat
from .travel import Motion, require_solver, run_sweep


class ChatArtifact(ChatPreview):
    name: Annotated[str, Field(pattern="^[a-z][a-z0-9_.-]{0,80}$")]
    offset: int = Field(ge=0, default=0)
    limit: int = Field(ge=1, le=65536, default=65536)


class Export(ChatPreview):
    references: list[FileID] = Field(default_factory=list, max_length=8)
    include_chat: bool = True
    motion_runs: list[Token] = Field(default_factory=list, max_length=16)


def project_chat_artifact(request: ChatArtifact) -> dict[str, object]:
    """Read an original preview file by visible chat run ID, preserving its recorded digest. No rebuild or approval."""
    project_chat_preview(request)
    return artifact(
        Artifact(
            handle=local_handle(request.run),
            name=request.name,
            offset=request.offset,
            limit=request.limit,
        )
    )


def project_review_export(request: Export) -> dict[str, object]:
    """Create a local offline ZIP of the chosen CAD, guide, decisions and conversation. Only specify references you are allowed to share. Conversation can contain excerpts. Never sends files."""
    chosen = project_chat_preview(request)
    root, manifest, *_ = verified_manifest(local_handle(request.run))
    key = {"project": request.project, "branch": request.branch}
    state = workflow_read(WorkflowProject(**key))
    rows = {r["id"]: r for r in state.get("attachments", [])}
    if set(request.references) - rows.keys():
        raise ValueError("Select references attached to this project")
    messages = (
        (saved_project_chat(ProjectChatRead(**key)) or {}).get("messages", [])
        if request.include_chat
        else []
    )
    conversation = [
        {
            k: m[k]
            for k in (
                "role",
                "text",
                "visual",
                "topic",
                "recorded_at",
                "iteration",
                "cadRun",
                "research",
                "guideReady",
            )
            if k in m
        }
        for m in messages
    ]
    info = {
        k: state.get(k)
        for k in ("brief_version", "review", "decision", "decision_answers", "notes")
    }
    guide = None
    if not manifest.get("iteration_phase"):
        data = snapshot(GuideTarget(**key, run=request.run), read_printer=False)
        guide = {
            k: data.get(k)
            for k in (
                "revision",
                "guide",
                "partial",
                "stale",
                "items",
                "saved_at",
                "draft_updated_at",
            )
        }

    def encode(obj):
        return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False).encode()

    with TemporaryDirectory(dir=outputs() / "v2") as folder:
        dest = Path(folder)
        with ZipFile(dest / "review.zip", "w", compression=ZIP_DEFLATED, compresslevel=4) as z:
            hashes = {}

            def add(name, content):
                hashes[name] = hashlib.sha256(content).hexdigest()
                z.writestr(name, content)

            for name in (
                "assembly.step",
                "assembly.glb",
                "source.json",
                "plan.json",
                "bom.csv",
                "brief-check-plan.json",
                "brief-checks.json",
                "properties.json",
                "provenance.json",
            ):
                if name in manifest["sha256"]:
                    add(name, signed_bytes(root, manifest, name))
            add("selection.json", encode(chosen))
            add("conversation.json", encode(conversation))
            add("decisions.json", encode(info))
            if guide:
                add("guide.json", encode(guide))
            for rid in sorted(set(request.references)):
                row = rows[rid]
                content = blob(row).read_bytes()
                if hashlib.sha256(content).hexdigest() != rid:
                    raise ValueError("Attachment changed")
                add("references/" + rid + row["extension"], content)
            checks = []
            for motion_id in dict.fromkeys(request.motion_runs):
                motion_root, case, *_ = verified_manifest(local_handle(motion_id))
                if (
                    case.get("status") != "preview_motion"
                    or case.get("selected") != request.run
                    or case.get("step_sha256") != manifest["sha256"]["assembly.step"]
                ):
                    raise ValueError("Only include motion runs on this exact preview")
                links = []
                for item in ("motion-case.json", "motion.json", "witness.svg"):
                    if item in case["sha256"]:
                        name = f"motion/{motion_id}/{item}"
                        add(name, signed_bytes(motion_root, case, item))
                        links.append(
                            f'<img src="{name}" width="100%" alt="Overlap section">'
                            if item.endswith(".svg")
                            else f'<a href="{name}">{item}</a>'
                        )
                checks.append(
                    "<p><b>"
                    + escape(motion_receipt(case)["summary"])
                    + "</b><br>"
                    + " · ".join(links)
                    + "</p>"
                )
            page = [
                """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Outpace review</title>
<style>body{font:17px/1.45 system-ui;color:#dae7ec;background:#10191e;margin:4% auto;padding:0 5%;max-width:900px;overflow-wrap:anywhere}a,b,h2{color:#62dbca}p,article{white-space:pre-wrap;background:#17262d;padding:16px;border-radius:9px}iframe{width:100%;height:450px;border:0}</style>
<h1>Outpace · CAD review</h1>Preview only · Physical operation unverified""",
                "<p>"
                + escape(str(manifest.get("label", request.run)))
                + " · "
                + request.run
                + "<br>STEP SHA-256 "
                + hashes.get("assembly.step", "unavailable")
                + "</p>",
                " · ".join(f'<a href="{escape(n)}">{escape(n)}</a>' for n in hashes),
                "<h2>Checks</h2>",
            ]
            page.extend(checks)
            for c in (manifest.get("brief_checks") or {}).get("checks", []):
                page.append(
                    "<p><b>"
                    + escape(c["status"] + " · " + c["label"])
                    + "</b><br>"
                    + escape(c["detail"])
                    + "</p>"
                )
            if guide and guide.get("guide"):
                page.append(
                    "<h2>Assembly · " + ("partial" if guide["partial"] else "draft") + "</h2>"
                )
                for limit in guide["guide"].get("limits", []):
                    page.append("<p>" + escape(limit) + "</p>")
                for i, step in enumerate(guide["guide"]["steps"], 1):
                    page.append(
                        f"<article><b>{i} · "
                        + escape(step["title"])
                        + "</b><br>"
                        + escape(step["action"])
                        + "<br>"
                        + escape(step["check"])
                        + "<br>"
                        + escape(", ".join(step.get("occurrences") or step["items"]))
                        + "</article>"
                    )
            page.append("<h2>Conversation</h2>")
            for m in conversation:
                page.append(
                    "<p><b>"
                    + escape(m.get("role", ""))
                    + "</b><br>"
                    + escape(m.get("text", ""))
                    + "</p>"
                )
                if m.get("visual"):
                    policy = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">"""
                    page.append(
                        '<iframe sandbox="allow-scripts" srcdoc="'
                        + escape(policy + m["visual"])
                        + '"></iframe>'
                    )
            add("index.html", "".join(page).encode())
            z.writestr("sha256.json", encode(hashes))
        return publish_files(
            dest,
            {
                "status": "review_copy",
                "name": "review.zip",
                "selected": request.run,
                "revision": manifest.get("revision"),
                "step_sha256": hashes.get("assembly.step"),
            },
        )


class PreviewMotion(ChatPreview):
    motion: Motion
    resume: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}[.][0-9a-f]{64}$")


def project_chat_motion(request: PreviewMotion) -> dict[str, object]:
    """Sweep the exact original STEP of a visible chat preview. Check explicit joints, nested slides and keepouts without creating a revision. A clear sweep does not establish working hardware."""
    require_solver()
    project_chat_preview(request)
    root, manifest, *_ = verified_manifest(local_handle(request.run))
    record = {
        "revision": manifest["revision"],
        "plan": json.loads(signed_bytes(root, manifest, "plan.json")),
    }
    return run_sweep(request, record, (root, manifest))


def motion_receipt(result):
    m = result["motion"]
    witness = m.get("witness") or {}
    summary = {
        "clear": "Nominal sweep clear",
        "unresolved": "Motion unresolved",
        "blocked": "Clearance blocked",
    }[m["status"]]
    if pair := witness.get("pair"):
        summary += " · " + " × ".join(pair)
    if "at" in witness:
        summary += f" at {witness['at']:.4g} {m.get('unit', '')}"
    if interval := witness.get("pair_first_gap_loss"):
        summary += f" · this pair first loses required gap between {interval[0]:.6f} and {interval[1]:.6f} {m.get('unit', '')}"
    if "overlap_mm3" in witness:
        summary += (
            f" · {witness['overlap_mm3']:.4g} mm³ overlap"
            if witness["overlap_mm3"]
            else f" · {witness['gap_mm']:.4g} mm gap"
        )
    return {
        "summary": summary,
        **{k: v for k, v in m.items() if k not in ("moving", "dynamics", "status")},
        "run": result["selected"],
        "revision": result["revision"],
    }
