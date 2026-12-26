"""Local CAD API and the optional private team HTTPS transport."""

import hmac
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect
from starlette.requests import Request as HTTPRequest
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from . import goals, integration, subsystem
from .agent_sessions import (
    Handoff,
    SessionTool,
    StartSession,
    agent_session_handoff,
    agent_session_start,
    agent_session_tool,
)
from .api import PROJECT_ROOT, Build, Request, build, catalog, explore, outputs
from .articulation import (
    Comparison,
    Mechanism,
    Repose,
    robot_articulate,
    robot_motion_compare,
    robot_motion_pose,
)
from .assembly_edit import (
    AssemblyEdit,
    AssemblyRevision,
    ExportCAD,
    ValidateExchange,
    edit,
    export_cad,
    read_revision,
    validate_exchange,
)
from .assembly_jobs import Job, SubmitJob, cancel, job_status, submit
from .assembly_layout import AssemblyLayout, layout
from .assembly_match import AssemblyMatch, match
from .bom import BOM, CompareBOM, OrderWorksheet, bom_compare, bom_generate, order_list_export
from .cad_heal import HealCAD, heal_cad
from .cad_ingest import (
    ImportCAD,
    RegisterCAD,
    UploadSource,
    finish_stream,
    import_cad,
    register,
    upload_path,
)
from .cam import cam_post, simulate_cam
from .cam import setup_plan as cam_setup
from .cam_inputs import CamSetup, PostCAM, SimulateCAM
from .cam_sequence import CamSequence, simulate_sequence
from .change import Accept, accept, preview, preview_merge
from .chat_iterations import (
    DesignCheckpoint,
    DesignReview,
    checkpoint,
    read_design_preview,
    review_design,
)
from .circuit_review import PowerCase, power_budget
from .delivery import BundleRef, FabricationPacket, artifact_manifest, fabrication_packet
from .design_review import ReviewRequest
from .design_review import review as read_engineering
from .design_search import (
    MaterializeCandidate,
    StudyDefinition,
    StudyPage,
)
from .design_search import study_define as define_study
from .design_search import study_materialize as materialize_study
from .design_search import study_results as read_study
from .design_workflow import (
    MAX_ATTACHMENT,
    AttachmentName,
    AttachmentRead,
    AttachmentRemove,
    AttachmentUpload,
    WorkflowActivity,
    WorkflowDecision,
    WorkflowEvidence,
    WorkflowFocus,
    WorkflowNotes,
    WorkflowProject,
    WorkflowReviewWrite,
    upload_attachment,
    workflow_activity,
    workflow_analyze,
    workflow_attach,
    workflow_attachment_read,
    workflow_attachment_remove,
    workflow_decision,
    workflow_focus,
    workflow_link_evidence,
    workflow_read,
    workflow_save_notes,
    workflow_save_review,
)
from .drawing import DrawingRef, DrawingRequest, drawing_inspect, drawing_preview
from .drawings import Drawings, generate_drawing, plan_drawing
from .dynamic_studies import (
    CompressionTest,
    MultiCamera,
    PowerTrain,
    Redesign,
    Transfer3D,
    drive_redesign,
    material_identify,
    stereo_reconstruct,
    transfer_3d,
    transfer_redesign,
)
from .eda import (
    BoardMove,
    CheckFit,
    ExportBoard,
    ImportBoard,
    ValidateBoard,
    eda_design_read,
    eda_export,
    eda_import,
    eda_plan,
    eda_validate,
    mcad_ecad_check,
)
from .electromechanical import (
    ElectromechanicalPlan,
    electromechanical_commit,
    electromechanical_plan,
)
from .engineering_evidence import AddEvidence, ReadEvidence, add_evidence, read_evidence
from .experiments import (
    GuideObserve,
    GuideStudy,
    RigTrack,
    SignalSync,
    guide_observe,
    guide_study,
    video_rig,
    video_signals,
)
from .fastener_options import CompareFasteners, joint_compare
from .harness import HarnessPlan, HarnessSimulation, harness_plan, simulation_export
from .harness_tree import HarnessTree, harness_tree_solve
from .imports import AssemblyReview, review
from .inspection import Inspect, inspect
from .joint_check import JointCase
from .joint_check import joint_check as run_joint_check
from .joint_sweep import ContinuousSweep
from .joint_sweep import sweep as sweep_joints
from .kitbot.service import KitBotTrial, kitbot_trial
from .linkage import FourBar, four_bar_solve
from .linkage_travel import FourBarTravel, four_bar_travel
from .make import MakeRequest, make_action
from .materials import AssignMaterial, LookupMaterial, MassProperties
from .materials import assign as assign_material
from .materials import lookup as lookup_material
from .materials import mass_properties as measure_mass
from .mechanisms import (
    MechanismMovie,
    MechanismQuery,
    MechanismScan,
    mechanism_recognize,
    mechanism_review,
    mechanism_video,
)
from .metrology import (
    GeometryMeasure,
    GeometryQuery,
    ReferenceResolve,
    geometry_measure,
    geometry_query,
    reference_resolve,
)
from .model_tree import ModelTree, feature_plan, page_tree
from .native_assembly import Fit, Tree, check_fit
from .native_assembly import solve as solve_mates
from .native_assembly import tree as native_tree
from .native_motion import MotionCase, plan_case
from .native_motion import run as run_native_motion
from .packages import Artifact, artifact, materialize
from .pcb_route import RouteBoard, eda_route
from .picture import ImageDesign, ImagePreview, image_to_cad, image_trace
from .profiles import ProfileCompose, profile_compose
from .project_archive import (
    CloneProject,
    ImportProject,
    import_project,
    project_bundle,
    project_clone,
)
from .project_chat import ProjectChatList, ProjectChatRead, list_project_chats, read_project_chat
from .project_history import (
    ProjectList,
    RevisionDiff,
    RevisionList,
    difference,
    history,
    project_open,
    projects,
)
from .project_parts import ProjectPartsRequest, project_parts
from .project_pdf import PDFSearch, workflow_pdf_search
from .project_setup import (
    ProjectConfigure,
    ProjectCreate,
    RequirementEdits,
    WorkspaceCapabilities,
    capabilities,
    configure_project,
    create_project,
    read_requirements,
    update_requirements,
)
from .project_timeline import ProjectTimeline, project_timeline
from .qualification import GateRequest, gate
from .qualification_replay import Replay, replay
from .recheck import Recheck, revision_recheck
from .release import Authorize
from .release import authorize as authorize_release
from .release import preflight as review_release
from .release import publish as publish_release
from .review_history import ReviewHistory, review_history
from .review_issues import ReviewIssueList, issue_list
from .revision_graph import BranchList, CreateBranch, branches, create_branch
from .revisions import (
    Conflict,
    Materialize,
    Merge,
    Missing,
    Read,
    Restore,
    StaleHead,
    Sweep,
    Write,
    commit,
    explore_enclosure,
    model_schema,
    read,
)
from .robot_compare import RobotComparison, robot_compare
from .robot_field import FieldTest, robot_field
from .robot_fleet import ExportHybrid, FleetStudy, robot_hybrid_export, robot_hybrid_study
from .robot_hybrid import RobotHybrid, robot_hybrid_preview
from .robot_inputs import RobotHistory, robot_inputs
from .robot_systems import Inventory, MountCheck, robot_mount_check, robot_subsystems
from .robot_video import VideoReview, robot_video_review
from .roller_requests import (
    RailSearch,
    Recovery,
    ResolutionStudy,
    roller_recovery,
    roller_redesign,
    roller_replay,
)
from .roller_studies import BankStudy, Survey, roller_compare, roller_survey
from .sharing.network import GrottoRequest, grotto_project
from .sharing.service import SharingRequest, project_share
from .sketch import SketchSolve, solve
from .sketch_chat import SketchInput, SketchRef, SketchTurn, sketch_chat, sketch_read, sketch_submit
from .sourcing_inputs import ProductKey
from .step_board import StepBoard, drawing_step
from .stock import parts_catalog
from .structural import ReadStructural, RunStructural, StructuralPlan, analysis_result, analysis_run
from .structural import case_plan as analysis_case_plan
from .studio.board import PlacementRequest, placement_action
from .study_jobs import (
    JobEvents,
    JobList,
    RetryStudy,
    SubmitStudy,
)
from .study_jobs import cancel as cancel_study
from .study_jobs import job_events as read_job_events
from .study_jobs import job_list as list_study_jobs
from .study_jobs import retry as retry_study
from .study_jobs import status as read_study_job
from .study_jobs import submit as submit_study
from .supplier_catalog import (
    CatalogLock,
    CatalogOffer,
    CatalogSearch,
    catalog_lock,
    catalog_offer,
    catalog_part_get,
    catalog_search,
)
from .synthesis import Synthesize, synthesize
from .team import (
    CURRENT,
    AccessUpdate,
    Forbidden,
    MemberPage,
    Review,
    TeamEmpty,
    TeamPage,
    access_update,
    audit,
    audit_list,
    authenticate,
    guard_request,
    members,
    redeem,
)
from .team import review as review_comments
from .team_transport import REDEEM, SESSION, can_call, session
from .thermal import RunThermal, ThermalPlan, thermal_case_plan, thermal_result, thermal_run
from .tolerance import ToleranceEvaluate, tolerance_evaluate
from .travel import Travel, analyze
from .video import VideoInspect, VideoReplay, VideoTrack, video_inspect, video_replay, video_track
from .viewer import (
    ViewerCompare,
    ViewerContext,
    ViewerFiles,
    ViewerHighlight,
    ViewerLibraries,
    ViewerOpen,
    ViewStyle,
    viewer_compare,
    viewer_context,
    viewer_files,
    viewer_highlight,
    viewer_libraries,
    viewer_open,
    viewer_set_view,
)
from .wiring import HarnessAssembly, harness_assembly

COMMANDS = {
    "/v2/analysis/joint/compare": (CompareFasteners, joint_compare),
    "/v2/eda/route": (RouteBoard, eda_route),
    "/v2/drawing/inspect": (DrawingRef, drawing_inspect),
    "/v2/drawing/preview": (DrawingRequest, drawing_preview),
    "/v2/drawing/step": (StepBoard, drawing_step),
    "/v2/sketch/submit": (SketchInput, sketch_submit),
    "/v2/sketch/chat": (SketchTurn, sketch_chat),
    "/v2/sketch/read": (SketchRef, sketch_read),
    "/v2/picture/trace": (ImageDesign, image_trace),
    "/v2/picture/preview": (ImagePreview, image_to_cad),
    "/v2/goals/goal-define": (goals.GoalRequest, goals.goal_define),
    "/v2/goals/goal-decompose": (goals.GoalRef, goals.goal_decompose),
    "/v2/goals/system-model": (goals.GoalRef, goals.system_model),
    "/v2/goals/architecture-generate": (goals.GoalPage, goals.architecture_generate),
    "/v2/goals/architecture-combine": (goals.GoalCross, goals.architecture_combine),
    "/v2/goals/flow-analyze": (goals.GoalChoice, goals.flow_analyze),
    "/v2/goals/bottleneck-find": (goals.GoalChoice, goals.bottleneck_find),
    "/v2/goals/sensitivity-analyze": (goals.GoalSweep, goals.sensitivity_analyze),
    "/v2/goals/experiment-plan": (goals.GoalRef, goals.experiment_plan),
    "/v2/goals/design-optimize": (goals.GoalRequest, goals.design_optimize),
    "/v2/goals/decision-explain": (goals.GoalRef, goals.decision_explain),
    "/v2/goals/decision-reconsider": (goals.Reconsider, goals.decision_reconsider),
    "/v2/goals/goal-video": (goals.GoalRef, goals.goal_video),
    "/v2/goals/goal-layout": (goals.GoalChoice, goals.goal_layout),
    "/v2/mechanisms/recognize": (MechanismScan, mechanism_recognize),
    "/v2/mechanisms/review": (MechanismQuery, mechanism_review),
    "/v2/mechanisms/video": (MechanismMovie, mechanism_video),
    "/v2/robots/subsystems": (Inventory, robot_subsystems),
    "/v2/robots/field": (FieldTest, robot_field),
    "/v2/robots/mount": (MountCheck, robot_mount_check),
    "/v2/robots/articulate": (Mechanism, robot_articulate),
    "/v2/robots/motion/pose": (Repose, robot_motion_pose),
    "/v2/robots/motion/compare": (Comparison, robot_motion_compare),
    "/v2/roller/survey": (Survey, roller_survey),
    "/v2/roller/replay": (ResolutionStudy, roller_replay),
    "/v2/roller/recovery": (Recovery, roller_recovery),
    "/v2/roller/redesign": (RailSearch, roller_redesign),
    "/v2/roller/compare": (BankStudy, roller_compare),
    "/v2/material/identify": (CompressionTest, material_identify),
    "/v2/transfer/3d": (Transfer3D, transfer_3d),
    "/v2/stereo/reconstruct": (MultiCamera, stereo_reconstruct),
    "/v2/transfer/redesign": (Redesign, transfer_redesign),
    "/v2/drive/redesign": (PowerTrain, drive_redesign),
    "/v2/guide/observe": (GuideObserve, guide_observe),
    "/v2/guide/study": (GuideStudy, guide_study),
    "/v2/video/rig": (RigTrack, video_rig),
    "/v2/video/signals": (SignalSync, video_signals),
    "/v2/video/inspect": (VideoInspect, video_inspect),
    "/v2/video/track": (VideoTrack, video_track),
    "/v2/video/replay": (VideoReplay, video_replay),
    "/v2/robots/video/review": (VideoReview, robot_video_review),
    "/v2/robots/kitbot": (KitBotTrial, kitbot_trial),
    "/v2/robots/fleet": (FleetStudy, robot_hybrid_study),
    "/v2/robots/export": (ExportHybrid, robot_hybrid_export),
    "/v2/robots/compare": (RobotComparison, robot_compare),
    "/v2/robots/inputs": (RobotHistory, robot_inputs),
    "/v2/robots/hybrid": (RobotHybrid, robot_hybrid_preview),
    "/v2/electrical/harness-assembly": (HarnessAssembly, harness_assembly),
    "/v2/revisions/recheck": (Recheck, revision_recheck),
    "/v2/sketch/profile": (ProfileCompose, profile_compose),
    "/v2/assembly/four-bar/travel": (FourBarTravel, four_bar_travel),
    "/v2/agent/handoff": (Handoff, agent_session_handoff),
    "/v2/electrical/harness-tree": (HarnessTree, harness_tree_solve),
    "/v2/assembly/four-bar": (FourBar, four_bar_solve),
    "/v2/agent/tool": (SessionTool, agent_session_tool),
    "/v2/agent/start": (StartSession, agent_session_start),
    "/v2/workflow/activity": (WorkflowActivity, workflow_activity),
    "/v2/make": (MakeRequest, make_action),
    "/v2/placements/action": (PlacementRequest, placement_action),
    "/v2/workflow/focus": (WorkflowFocus, workflow_focus),
    "/v2/workflow/decision": (WorkflowDecision, workflow_decision),
    "/v2/workflow/evidence": (WorkflowEvidence, workflow_link_evidence),
    "/v2/workflow/review": (WorkflowReviewWrite, workflow_save_review),
    "/v2/workflow/analyze": (WorkflowProject, workflow_analyze),
    "/v2/workflow/attachments/remove": (AttachmentRemove, workflow_attachment_remove),
    "/v2/workflow/pdf/search": (PDFSearch, workflow_pdf_search),
    "/v2/workflow/attachments/read": (AttachmentRead, workflow_attachment_read),
    "/v2/workflow/attachments": (AttachmentUpload, workflow_attach),
    "/v2/workflow/notes": (WorkflowNotes, workflow_save_notes),
    "/v2/workflow/read": (WorkflowProject, workflow_read),
    "/v2/catalog/search": (CatalogSearch, catalog_search),
    "/v2/catalog/part": (ProductKey, catalog_part_get),
    "/v2/catalog/lock": (CatalogLock, catalog_lock),
    "/v2/catalog/offer": (CatalogOffer, catalog_offer),
    "/v2/engineering/review": (ReviewRequest, read_engineering),
    "/v2/electrical/power": (PowerCase, power_budget),
    "/v2/parts/estimate": (ProjectPartsRequest, project_parts),
    "/v2/bom/generate": (BOM, bom_generate),
    "/v2/bom/compare": (CompareBOM, bom_compare),
    "/v2/bom/order-list": (OrderWorksheet, order_list_export),
    "/v2/artifacts/manifest": (BundleRef, artifact_manifest),
    "/v2/release/packet": (FabricationPacket, fabrication_packet),
    "/v2/release/preflight": (BundleRef, review_release),
    "/v2/release/authorize": (Authorize, authorize_release),
    "/v2/release/publish": (BundleRef, publish_release),
    "/v2/artifacts/register": (RegisterCAD, register),
    "/v2/eda/harness": (HarnessPlan, harness_plan),
    "/v2/analysis/simulation-export": (HarnessSimulation, simulation_export),
    "/v2/eda/change/plan": (ElectromechanicalPlan, electromechanical_plan),
    "/v2/eda/change/commit": (BundleRef, electromechanical_commit),
    "/v2/eda/import": (ImportBoard, eda_import),
    "/v2/eda/read": (BundleRef, eda_design_read),
    "/v2/eda/plan": (BoardMove, eda_plan),
    "/v2/eda/validate": (ValidateBoard, eda_validate),
    "/v2/eda/fit": (CheckFit, mcad_ecad_check),
    "/v2/eda/export": (ExportBoard, eda_export),
    "/v2/cad/import": (ImportCAD, import_cad),
    "/v2/cad/export": (ExportCAD, export_cad),
    "/v2/cad/heal": (HealCAD, heal_cad),
    "/v2/cam/sequence": (CamSequence, simulate_sequence),
    "/v2/cam/setup": (CamSetup, cam_setup),
    "/v2/cam/simulate": (SimulateCAM, simulate_cam),
    "/v2/cam/post": (PostCAM, cam_post),
    "/v2/evidence/add": (AddEvidence, add_evidence),
    "/v2/evidence/read": (ReadEvidence, read_evidence),
    "/v2/cad/validate": (ValidateExchange, validate_exchange),
    "/v2/assembly": (AssemblyReview, review),
    "/v2/assembly/edit": (AssemblyEdit, edit),
    "/v2/assembly/revision": (AssemblyRevision, read_revision),
    "/v2/assembly/match": (AssemblyMatch, match),
    "/v2/assembly/layout": (AssemblyLayout, layout),
    "/v2/assembly/tree": (Tree, native_tree),
    "/v2/assembly/mates/solve": (Write, solve_mates),
    "/v2/assembly/mates/preview": (Write, preview),
    "/v2/assembly/fit": (Fit, check_fit),
    "/v2/motion/plan": (MotionCase, plan_case),
    "/v2/motion/run": (MotionCase, run_native_motion),
    "/v2/drawings/plan": (Drawings, plan_drawing),
    "/v2/drawings/generate": (Drawings, generate_drawing),
    "/v2/analysis/joint": (JointCase, run_joint_check),
    "/v2/materials/lookup": (LookupMaterial, lookup_material),
    "/v2/materials/assign": (AssignMaterial, assign_material),
    "/v2/analysis/mass": (MassProperties, measure_mass),
    "/v2/analysis/plan": (StructuralPlan, analysis_case_plan),
    "/v2/analysis/run": (RunStructural, analysis_run),
    "/v2/analysis/result": (ReadStructural, analysis_result),
    "/v2/analysis/thermal/plan": (ThermalPlan, thermal_case_plan),
    "/v2/analysis/thermal/run": (RunThermal, thermal_run),
    "/v2/analysis/thermal/result": (BundleRef, thermal_result),
    "/v2/assembly/sweep": (ContinuousSweep, sweep_joints),
    "/v2/assembly/jobs/start": (SubmitJob, submit),
    "/v2/assembly/jobs/status": (Job, job_status),
    "/v2/assembly/jobs/cancel": (Job, cancel),
    "/v2/qualification": (GateRequest, gate),
    "/v2/qualification/replay": (Replay, replay),
    "/v2/inspect": (Inspect, inspect),
    "/v2/motion": (Travel, analyze),
    "/v2/synthesize": (Synthesize, synthesize),
    "/v1/screen": (Request, explore),
    "/v1/build": (Build, build),
    "/v2/revisions": (Write, commit),
    "/v2/design/checkpoints/preview": (DesignCheckpoint, checkpoint),
    "/v2/design/review/preview": (DesignReview, review_design),
    "/v2/design/preview/read": (BundleRef, read_design_preview),
    "/v2/projects/chat/list": (ProjectChatList, list_project_chats),
    "/v2/projects/timeline": (ProjectTimeline, project_timeline),
    "/v2/projects/chat/read": (ProjectChatRead, read_project_chat),
    "/v2/viewer/open": (ViewerOpen, viewer_open),
    "/v2/viewer/libraries": (ViewerLibraries, viewer_libraries),
    "/v2/viewer/files": (ViewerFiles, viewer_files),
    "/v2/viewer/context": (ViewerContext, viewer_context),
    "/v2/viewer/highlight": (ViewerHighlight, viewer_highlight),
    "/v2/viewer/compare": (ViewerCompare, viewer_compare),
    "/v2/viewer/style": (ViewStyle, viewer_set_view),
    "/v2/changes/preview": (Write, preview),
    "/v2/changes/commit": (Accept, accept),
    "/v2/sketch/solve": (SketchSolve, solve),
    "/v2/workspace/capabilities": (WorkspaceCapabilities, capabilities),
    "/v2/projects/create": (ProjectCreate, create_project),
    "/v2/projects/configure": (ProjectConfigure, configure_project),
    "/v2/requirements/read": (Read, read_requirements),
    "/v2/requirements/update": (RequirementEdits, update_requirements),
    "/v2/projects/list": (ProjectList, projects),
    "/v2/projects/open": (Read, project_open),
    "/v2/projects/bundle": (Read, project_bundle),
    "/v2/projects/import": (ImportProject, import_project),
    "/v2/projects/grotto": (GrottoRequest, grotto_project),
    "/v2/projects/share": (SharingRequest, project_share),
    "/v2/projects/clone": (CloneProject, project_clone),
    "/v2/revisions/list": (RevisionList, history),
    "/v2/revisions/diff": (RevisionDiff, difference),
    "/v2/revisions/branches": (BranchList, branches),
    "/v2/revisions/branch": (CreateBranch, create_branch),
    "/v2/revisions/merge/preview": (Merge, preview_merge),
    "/v2/revisions/restore": (Restore, preview),
    "/v2/model/tree": (ModelTree, page_tree),
    "/v2/features/plan": (Write, feature_plan),
    "/v2/read": (Read, read),
    "/v2/sweep": (Sweep, explore_enclosure),
    "/v2/build": (Materialize, materialize),
    "/v2/artifact": (Artifact, artifact),
    "/v2/studies/define": (StudyDefinition, define_study),
    "/v2/studies/submit": (SubmitStudy, submit_study),
    "/v2/studies/results": (StudyPage, read_study),
    "/v2/studies/materialize": (MaterializeCandidate, materialize_study),
    "/v2/jobs/status": (Job, read_study_job),
    "/v2/jobs/list": (JobList, list_study_jobs),
    "/v2/jobs/events": (JobEvents, read_job_events),
    "/v2/jobs/cancel": (Job, cancel_study),
    "/v2/jobs/retry": (RetryStudy, retry_study),
    SESSION: (TeamEmpty, session),
    REDEEM: (TeamEmpty, session),
    "/v2/team/subsystem-draft": (subsystem.Draft, subsystem.save_draft),
    "/v2/team/subsystem-versions": (subsystem.DraftQuery, subsystem.drafts),
    "/v2/team/subsystem-submit": (subsystem.Submit, subsystem.submit),
    "/v2/team/assembly-integrate": (subsystem.Combine, subsystem.integrate),
    "/v2/team/assembly-candidates": (integration.Board, integration.board),
    "/v2/team/assembly-decide": (integration.Decision, integration.change),
    "/v2/team/assembly-promote": (integration.Pinned, integration.change),
    "/v2/team/members": (MemberPage, members),
    "/v2/team/access": (AccessUpdate, access_update),
    "/v2/team/review": (Review, review_comments),
    "/v2/team/audit": (TeamPage, audit_list),
    "/v2/geometry/query": (GeometryQuery, geometry_query),
    "/v2/geometry/measure": (GeometryMeasure, geometry_measure),
    "/v2/analysis/tolerance": (ToleranceEvaluate, tolerance_evaluate),
    "/v2/geometry/resolve": (ReferenceResolve, reference_resolve),
    "/v2/review/history": (ReviewHistory, review_history),
    "/v2/review/issues": (ReviewIssueList, issue_list),
}


def authorized_project(header):
    projects = os.getenv("MCCAD_PROJECTS")
    if projects is not None:
        root = outputs() / "projects"
        configured = json.loads(projects)
        if (
            not isinstance(configured, dict)
            or not all(
                isinstance(name, str)
                and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name)
                and isinstance(secret, str)
                and secret
                for name, secret in configured.items()
            )
            or len(configured.values()) != len(set(configured.values()))
        ):
            raise RuntimeError("invalid Outpace project token configuration")
        match = None
        for name, secret in configured.items():
            if hmac.compare_digest(header.encode(), ("Bearer " + secret).encode()):
                match = root / name
        return match
    token = os.getenv("MCCAD_TOKEN")
    return (
        outputs()
        if token and hmac.compare_digest(header.encode(), ("Bearer " + token).encode())
        else None
    )


async def dispatch(req: HTTPRequest):
    mode = os.getenv("MCCAD_TEAM", "0")
    if mode not in {"0", "1"}:
        return JSONResponse({"error": "Invalid team service configuration"}, 503)
    if mode == "1":
        return await team_dispatch(req)
    if req.url.path.startswith("/v2/team/"):
        return JSONResponse({"error": "Team service is disabled"}, 403)
    try:
        scope = authorized_project(req.headers.get("authorization", ""))
    except (ValueError, RuntimeError):
        return JSONResponse({"error": "invalid project configuration"}, 503)
    if scope is None:
        return JSONResponse({"error": "unauthorized"}, 401)
    context = PROJECT_ROOT.set(scope)
    try:
        return await project_dispatch(req)
    finally:
        PROJECT_ROOT.reset(context)


async def team_dispatch(req):
    root, route = outputs(), req.url.path
    header = req.headers.get("authorization", "")
    headers = {"Cache-Control": "no-store"}
    if req.url.scheme != "https" and (
        req.client is None or req.client.host not in {"127.0.0.1", "::1"}
    ):
        return JSONResponse(
            {"error": "The private team service requires HTTPS"}, 403, headers=headers
        )
    if req.method == "POST" and route == REDEEM:
        result = await run_in_threadpool(redeem, root, header)
        if result:
            return JSONResponse(result, headers=headers)
        return JSONResponse({"error": "Invalid or expired invitation"}, 401, headers=headers)
    actor = await run_in_threadpool(authenticate, root, header)
    if actor is None:
        headers["WWW-Authenticate"] = "Bearer"
        return JSONResponse({"error": "unauthorized"}, 401, headers=headers)
    if req.method != "POST" or not can_call(actor, route):
        await run_in_threadpool(audit, actor, "request.denied", route="restricted")
        return JSONResponse(
            {"error": "Operation is outside the project role"}, 403, headers=headers
        )
    context = PROJECT_ROOT.set(actor.workspace)
    identity = CURRENT.set(actor)
    try:
        response = await project_dispatch(req)
        response.headers.update(headers)
        return response
    finally:
        CURRENT.reset(identity)
        PROJECT_ROOT.reset(context)


def run_command(route, action, request):
    actor = CURRENT.get()
    guard_request(actor, route, request)
    result = action(request)
    if actor and route not in {"/v2/team/audit", "/v2/team/access", "/v2/team/review"}:
        details = {
            key: result[key] for key in ("revision", "run") if isinstance(result.get(key), str)
        }
        if isinstance(request, Artifact):
            details.update(
                run=request.handle.split(".", 1)[0], name=request.name, offset=request.offset
            )
        audit(actor, "request.ok", route=route, **details)
    return result


async def project_dispatch(req):
    if req.method == "PUT":
        if req.url.path.startswith("/v2/workflow/attachments/"):
            return await workflow_upload(req)
        return await upload(req)
    if req.method in ("GET", "HEAD"):
        if req.url.path == "/v2/catalog":
            return JSONResponse(parts_catalog())
        if req.url.path == "/v2/model":
            return JSONResponse(model_schema())
        if req.url.path == "/v1/catalog":
            return JSONResponse(catalog())
        run, name = req.path_params["run"], req.path_params["name"]
        if re.fullmatch("[0-9a-f]{32}", run) and re.fullmatch("[a-z][a-z0-9_.]+", name):
            root = outputs() / run
            manifest = root / "manifest.json"
            if manifest.is_file() and (
                name == "manifest.json" or name in json.loads(manifest.read_text())["sha256"]
            ):
                return FileResponse(root / name, filename=name)
        return JSONResponse({"error": "unknown artifact"}, 404)
    raw = bytearray()
    limit = (
        1048576
        if req.url.path in ("/v2/picture/trace", "/v2/picture/preview", "/v2/robots/compare")
        else 65536
    )
    if req.url.path == "/v2/workflow/attachments":
        limit = 12 * 1024 * 1024
    if req.url.path in ("/v2/sketch/submit", "/v2/drawing/step"):
        limit = 7 * 1024 * 1024
    if req.url.path == "/v2/video/signals":
        limit = 5 * 1024 * 1024
    async for chunk in req.stream():
        if len(raw) + len(chunk) > limit:
            return JSONResponse({"error": "request too large"}, 413)
        raw.extend(chunk)
    cls, action = COMMANDS[req.url.path]
    try:
        result = await run_in_threadpool(
            run_command, req.url.path, action, cls.model_validate_json(raw)
        )
    except ValidationError as e:
        return JSONResponse({"error": e.errors(include_input=False, include_context=False)}, 422)
    except Forbidden as e:
        actor = CURRENT.get()
        if actor:
            await run_in_threadpool(audit, actor, "request.denied", route=req.url.path)
        return JSONResponse({"error": str(e)}, 403)
    except StaleHead as e:
        actor = CURRENT.get()
        if actor:
            await run_in_threadpool(
                audit, actor, "revision.conflict", route=req.url.path, **e.details
            )
        return JSONResponse({"error": str(e), "conflict": e.details}, 409)
    except Conflict as e:
        return JSONResponse({"error": str(e)}, 409)
    except Missing as e:
        return JSONResponse({"error": str(e)}, 404)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, 422)
    except (RuntimeError, ImportError, ArithmeticError) as e:
        return JSONResponse({"error": str(e)}, 503)
    return JSONResponse(result)


async def workflow_upload(req):
    try:
        target = AttachmentName.model_validate(req.path_params)
        data = bytearray()
        async for chunk in req.stream():
            if len(data) + len(chunk) > MAX_ATTACHMENT:
                return JSONResponse({"error": "Attachment exceeds 64 MiB"}, 413)
            data.extend(chunk)
        result = await run_in_threadpool(upload_attachment, target, bytes(data))
    except (ValueError, ClientDisconnect) as error:
        return JSONResponse({"error": str(error)}, 422)
    return JSONResponse(result)


async def upload(req):
    """Stream a large CAD or project file with bounded disk usage rather than buffering a JSON body."""
    length = req.headers.get("content-length", "")
    if not re.fullmatch("[1-9][0-9]{0,18}", length):
        return JSONResponse({"error": "A positive Content-Length is required"}, 411)
    try:
        source = UploadSource(**req.path_params, size=int(length))
    except ValidationError as exc:
        return JSONResponse({"error": exc.errors(include_input=False, include_context=False)}, 422)
    try:
        parent = upload_path(source).parent
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, 413)
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".incoming-", dir=parent) as temp:
        spool = Path(temp) / "source.part"
        received = 0
        try:
            with spool.open("wb") as output:
                async for chunk in req.stream():
                    received += len(chunk)
                    if received > source.size:
                        return JSONResponse({"error": "Body exceeds Content-Length"}, 413)
                    await run_in_threadpool(output.write, chunk)
            if received != source.size:
                return JSONResponse({"error": "Body is shorter than Content-Length"}, 422)
            return JSONResponse(await run_in_threadpool(finish_stream, source, spool))
        except ClientDisconnect:
            return JSONResponse({"error": "File upload was interrupted"}, 400)
        except Conflict as exc:
            return JSONResponse({"error": str(exc)}, 409)


app = Starlette(
    routes=[
        Route("/v2/catalog", dispatch, methods=["GET"]),
        Route("/v2/model", dispatch, methods=["GET"]),
        Route("/v1/catalog", dispatch, methods=["GET"]),
        Route("/v2/uploads/{format}/{sha256}", dispatch, methods=["PUT"]),
        Route("/v2/workflow/attachments/{project}/{branch}/{filename}", dispatch, methods=["PUT"]),
        *(Route(path, dispatch, methods=["POST"]) for path in COMMANDS),
        Route("/v1/artifacts/{run}/{name}", dispatch, methods=["GET"]),
    ]
)


if __name__ == "__main__":
    team = os.getenv("MCCAD_TEAM") == "1"
    if not team and not (os.getenv("MCCAD_TOKEN") or os.getenv("MCCAD_PROJECTS")):
        raise SystemExit("Set MCCAD_TOKEN, MCCAD_PROJECTS or MCCAD_TEAM=1 for this session")
    host = os.getenv("MCCAD_TEAM_BIND", "127.0.0.1") if team else "127.0.0.1"
    port = int(os.getenv("MCCAD_TEAM_PORT", "8765")) if team else 8765
    cert = os.getenv("MCCAD_TEAM_CERT") if team else None
    key = os.getenv("MCCAD_TEAM_KEY") if team else None
    if bool(cert) != bool(key) or (host not in {"localhost", "127.0.0.1", "::1"} and not cert):
        raise SystemExit("Specify a TLS certificate and key for a non-loopback team service")
    uvicorn.run(
        app,
        host=host,
        port=port,
        limit_concurrency=12 if team else 4,
        ssl_certfile=cert,
        ssl_keyfile=key,
    )
