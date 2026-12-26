"""Desktop MCP result delivery. Never attribute a call to the frontmost window."""

import asyncio
import json
import logging
import re
import time
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from mcp.server.fastmcp import FastMCP

from .api import outputs
from .chat_results import TITLES, receipts
from .chat_routing import TOOL_TOPICS, TOPIC_IDS
from .project_chat import ProjectChatLocation, saved_project_chat

# Actions already produce a native workflow, viewer, STEP or chat event. Passive
# reads and transport controls also stay out of the conversation.
PASSIVE = frozenset(
    [
        "agent_session_start",
        "agent_session_tool",
        "agent_session_handoff",
        "artifact_manifest",
        "artifact_read",
        "artifact_register",
        "assembly_job_start",
        "assembly_job_cancel",
        "catalog_list",
        "catalog_offer",
        "design_schema",
        "desktop_context",
        "desktop_present",
        "equipment_catalog",
        "evidence_read",
        "job_list",
        "job_events",
        "project_chat_list",
        "project_chat_progress",
        "project_chat_read",
        "project_sources",
        "project_handoff",
        "project_chat_preview",
        "project_review_export",
        "project_chat_artifact",
        "workflow_attach_registered",
        "project_create",
        "project_import",
        "project_clone",
        "project_list",
        "project_open",
        "project_share",
        "grotto_project",
        "revision_list",
        "revision_branch_list",
        "project_timeline",
        "reference_resolve",
        "requirements_read",
        "sketch_read",
        "studio_history",
        "studio_control",
        "studio_chat",
        "placement_action",
        "make_action",
        "subsystem_draft",
        "subsystem_versions",
        "assembly_candidates",
        "viewer_cad_version",
        "viewer_compare",
        "viewer_context",
        "outpace_connect",
        "viewer_design_preview",
        "viewer_files",
        "viewer_highlight",
        "viewer_libraries",
        "viewer_make_guide",
        "viewer_open",
        "viewer_production",
        "viewer_set_view",
        "workflow_activity_append",
        "workflow_analyze",
        "workflow_attach",
        "workflow_attachment_read",
        "workflow_attachment_remove",
        "workflow_decision",
        "workflow_focus",
        "workflow_link_evidence",
        "workflow_pdf_search",
        "workflow_read",
        "workflow_save_notes",
        "workflow_save_review",
        "workspace_capabilities",
        "workshop_read",
        "workshop_save",
        "make_guide_read",
    ]
)

ADDITIONAL = {
    "environment": "goal_define goal_decompose requirements_update",
    "options": """architecture_combine architecture_generate design_optimize decision_reconsider
        experiment_plan goal_layout robot_hybrid_study study_screen candidate_build system_model""",
    "simulate": """assembly_sweep bottleneck_find design_motion project_chat_motion enclosure_sweep flow_analyze goal_video
        mechanism_video robot_motion_compare robot_motion_pose roller_compare roller_replay
        sensitivity_analyze transfer_3d video_replay video_track viewer_goal_compare viewer_path_compare""",
    "checks": """design_inspect evidence_add issue_list kitbot_trial mechanism_review qualification_gate
        qualification_replay robot_mount_check robot_video_review roller_survey video_inspect video_signals""",
    "parts": "project_parts project_production material_identify",
    "electrical": "electromechanical_commit",
    "purchasing": "bom_compare order_list_export",
    "assembly": "assembly_decide assembly_promote assembly_integrate subsystem_submit assembly_compose_preview assembly_job_query assembly_layout assembly_match assembly_mate_plan",
    "make": """cam_post drawing_step export_manufacturing_files prepare_make_layout prepare_make_plate
        prepare_print_step project_print_bed release_authorize release_publish robot_hybrid_export""",
    "history": "change_commit revision_branch revision_diff revision_merge_preview revision_restore revision_write",
    "design": """cad_heal design_synthesize design_iteration_preview design_preview_read design_review_preview
        drive_redesign guide_observe guide_study mechanism_recognize project_bundle revision_build
        robot_articulate robot_field robot_subsystems roller_recovery roller_redesign sketch_chat
        sketch_submit stereo_reconstruct transfer_redesign video_rig viewer_measure_selection""",
}
PANELS = {key: panel for panel, tools in ADDITIONAL.items() for key in tools.split()}


def result_folder(project, branch):
    scope = sha256(f"{project}/{branch}".encode()).hexdigest()
    return outputs() / "desktop" / "panel-activity" / (scope + ".results")


def _owner(request, value):
    """Trust a validated native source, explicit project or a verified signed CAD bundle."""
    from .delivery import signed_bytes
    from .packages import verified_manifest
    from .project_parts import stored_result

    if not isinstance(request, dict):
        return None
    source = request.get("source")
    if not isinstance(source, dict) or source.get("kind") not in {"native", "bundle"}:
        source = {}
    project = request.get("project") or source.get("project")
    branch = request.get("branch") or source.get("branch") or "main"
    if (
        project
        and source.get("project")
        and (project, branch) != (source["project"], source.get("branch", "main"))
    ):
        return None
    handle = request.get("handle") or source.get("handle") or value.get("handle")
    run = request.get("run") or value.get("run")
    bundle = None
    if isinstance(handle, str) and re.fullmatch(r"[0-9a-f]{32}\.[0-9a-f]{64}", handle):
        bundle = verified_manifest(handle)[:2]
    elif isinstance(run, str) and re.fullmatch(r"[0-9a-f]{32}", run):
        bundle = stored_result(run)
    run = None
    if bundle:
        directory, manifest = bundle
        owner = manifest.get("project")
        if not owner and "provenance.json" in manifest.get("sha256", {}):
            owner = json.loads(signed_bytes(directory, manifest, "provenance.json")).get("project")
        if owner:
            pinned = owner, manifest.get("branch") or "main"
            if project and (project, branch) != pinned:
                return None
            project, branch = pinned
            run = manifest.get("run")
    if not project:
        return None
    location = ProjectChatLocation(project=project, branch=branch)
    chat = saved_project_chat(location)
    if not chat or (chat.get("project"), chat.get("branch") or "main") != (project, branch):
        return None
    return project, branch, run


def publish(name, request, value):
    if name in PASSIVE or name not in PANELS and name not in TOOL_TOPICS:
        return
    if not isinstance(value, dict) or value.get("error") or value.get("rejected"):
        return
    if name in {"job_status", "assembly_job_query"} and value.get("state") not in {
        "complete",
        "completed",
    }:
        return
    owner = _owner(request, value)
    if not owner:
        return
    project, branch, run = owner
    topic = PANELS.get(name, TOOL_TOPICS.get(name, "design"))
    topic = TOPIC_IDS.get(topic, topic)
    if topic == "inline":
        topic = "design"
    tool = "estimate_viewed_parts" if name == "project_parts" else name
    title = TITLES.get(tool, name.replace("_", " ").capitalize())
    if name == "project_chat_motion":
        from .review_export import motion_receipt

        value = motion_receipt(value)
        run = value["run"]
        title = "Motion check"
    receipt = None
    plate = None
    if name in {"prepare_make_plate", "prepare_print_step", "export_manufacturing_files"}:
        receipt = value
    if name == "prepare_make_layout":
        receipt = value.get("receipt")
        plate = {k: value[k] for k in ("run", "parts", "area", "paths")}
        title = "Print bed layout"
        value = {
            "summary": f"{len(plate['parts'])} pieces · {request['machine']['name']}",
            "parts": plate["parts"],
            "width_mm": plate["area"]["width"],
            "depth_mm": plate["area"]["depth"],
        }
    if receipt and receipt.get("run") == run:
        receipt = {
            k: receipt[k]
            for k in (
                "run",
                "revision",
                "folder",
                "process",
                "part",
                "files",
                "label",
                "warning",
                "plate",
            )
            if k in receipt
        }
        if name == "prepare_make_layout":
            receipt["setup"] = {"copies": plate["parts"], "equipment": request["machine"]}
        if name == "export_manufacturing_files":
            receipt["setup"] = {
                "copies": [],
                **{
                    k: v
                    for k, v in request.get("choice", {}).items()
                    if k in {"material", "finish", "tolerances"}
                },
            }
        value = {
            "summary": receipt["label"],
            "process": receipt["process"],
            "warning": receipt["warning"],
        }
    else:
        receipt = None
    for result in receipts(tool, value, destination=topic, title=title):
        label = title + " · " + result["summary"]
        row = {
            "text": label,
            "panel": topic,
            "kind": "update",
            "work": result,
            "run": run,
            "origin": "design",
        }
        if receipt:
            row["manufacturing"] = receipt
        elif plate:
            row["layout"] = plate
        key = sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        folder = result_folder(project, branch)
        folder.mkdir(parents=True, exist_ok=True)
        final = folder / (key + ".json")
        if final.exists():
            return
        # Write once. The app owns its unread index and conversation file.
        body = json.dumps({**row, "id": "mcp-" + key, "recorded_at": time.time()}, allow_nan=False)
        with NamedTemporaryFile("w", dir=folder, delete=False) as stream:
            temp = Path(stream.name)
        try:
            temp.write_text(body)
            temp.replace(final)
        finally:
            temp.unlink(missing_ok=True)


class DesktopServer(FastMCP):
    async def call_tool(self, name, arguments):
        result = await super().call_tool(name, arguments)
        if isinstance(result, tuple) and len(result) == 2 and name not in PASSIVE:
            try:
                await asyncio.to_thread(publish, name, arguments.get("request", {}), result[1])
            except Exception:  # noqa: BLE001 - a completed operation must never be retried for logging
                # A note failure must never turn a completed operation into a
                # failed call that a client might retry.
                logging.getLogger(__name__).warning("Could not store a desktop result for %s", name)
        return result
