"""Local stdio server. Machine-readable messages only on stdout."""

import asyncio
import os

from mcp.server.fastmcp import FastMCP

from . import goals, integration, simulator_modules, subsystem
from .agent_sessions import SessionTool, StartSession, agent_session_handoff
from .agent_sessions import agent_session_start as start_session
from .agent_sessions import agent_session_tool as use_session
from .api import Build, Request, build, catalog, explore
from .articulation import robot_articulate, robot_motion_compare, robot_motion_pose
from .assembly_choice import AssemblyChoice, compose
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
from .assembly_inspection import InspectAssembly, inspect_bundle
from .assembly_jobs import Job, SubmitJob, cancel, submit
from .assembly_jobs import job_status as assembly_status
from .assembly_layout import AssemblyLayout, layout
from .assembly_match import AssemblyMatch, match
from .bom import BOM, CompareBOM, OrderWorksheet
from .bom import bom_compare as compare_bom
from .bom import bom_generate as generate_bom
from .bom import order_list_export as export_order_worksheet
from .cad_heal import HealCAD, heal_cad
from .cad_ingest import ImportCAD, RegisterCAD, import_cad, register
from .cam import cam_post as release_cam
from .cam import setup_plan as plan_cam
from .cam import simulate_cam
from .cam_inputs import CamSetup, PostCAM, SimulateCAM
from .cam_sequence import simulate_sequence
from .change import Accept, accept, preview, preview_merge
from .chat_iterations import (
    DesignCheckpoint,
    DesignReview,
    checkpoint,
    read_design_preview,
    review_design,
)
from .circuit_review import PowerCase, power_budget
from .delivery import BundleRef, FabricationPacket
from .delivery import artifact_manifest as list_artifacts
from .delivery import fabrication_packet as build_packet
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
    workflow_activity,
    workflow_analyze,
    workflow_attach,
    workflow_attach_registered,
    workflow_attachment_read,
    workflow_attachment_remove,
    workflow_decision,
    workflow_focus,
    workflow_link_evidence,
    workflow_read,
    workflow_save_notes,
    workflow_save_review,
)
from .drawing import drawing_inspect, drawing_preview
from .drawings import Drawings, generate_drawing, plan_drawing
from .dynamic_studies import (
    drive_redesign,
    material_identify,
    stereo_reconstruct,
    transfer_3d,
    transfer_redesign,
)
from .eda import BoardMove, CheckFit, ExportBoard, ImportBoard, ValidateBoard
from .eda import eda_design_read as read_board
from .eda import eda_export as export_board
from .eda import eda_import as import_board
from .eda import eda_plan as plan_board
from .eda import eda_validate as validate_board
from .eda import mcad_ecad_check as check_ecad
from .electrical import wire_assembly
from .electromechanical import ElectromechanicalPlan
from .electromechanical import electromechanical_commit as accept_electromechanical
from .electromechanical import electromechanical_plan as plan_electromechanical
from .engineering_evidence import AddEvidence, ReadEvidence, add_evidence, read_evidence
from .experiments import guide_observe, guide_study, video_rig, video_signals
from .fastener_options import joint_compare
from .harness import HarnessPlan, HarnessSimulation
from .harness import harness_plan as route_harness
from .harness import simulation_export as export_simulation
from .harness_tree import harness_tree_solve
from .imports import AssemblyReview, review
from .inspection import Inspect, inspect
from .joint_check import JointCase
from .joint_check import joint_check as run_joint_check
from .joint_sweep import ContinuousSweep
from .joint_sweep import sweep as sweep_joints
from .kitbot.service import kitbot_trial
from .linkage import four_bar_solve
from .linkage_travel import four_bar_travel
from .make import make_action
from .materials import AssignMaterial, LookupMaterial, MassProperties
from .materials import assign as assign_material
from .materials import lookup as lookup_material
from .materials import mass_properties as measure_mass
from .mechanisms import mechanism_recognize, mechanism_review, mechanism_video
from .metrology import GeometryMeasure, GeometryQuery, ReferenceResolve
from .metrology import geometry_measure as measure_geometry
from .metrology import geometry_query as query_geometry
from .metrology import reference_resolve as resolve_reference
from .model_tree import ModelTree, page_tree
from .model_tree import feature_plan as compile_feature_plan
from .native_assembly import Fit, Tree, check_fit
from .native_assembly import solve as solve_mates
from .native_assembly import tree as native_tree
from .native_motion import MotionCase, plan_case
from .native_motion import run as run_native_motion
from .packages import Artifact, artifact, materialize
from .pcb_route import eda_route
from .picture import image_to_cad, image_trace
from .print_bed import PrintBedRequest, project_print_bed
from .production import ProductionRequest, project_production
from .profiles import profile_compose
from .project_archive import (
    CloneProject,
    ImportProject,
    import_project,
)
from .project_archive import project_bundle as export_native_project
from .project_archive import project_clone as clone_native_project
from .project_chat import (
    ProjectChatList,
    ProjectChatRead,
    ProjectHandoff,
    list_project_chats,
    read_project_chat,
)
from .project_chat import project_handoff as handle_handoff
from .project_history import (
    ProjectList,
    RevisionDiff,
    RevisionList,
    difference,
    history,
    projects,
)
from .project_history import project_open as open_native_project
from .project_parts import ProjectPartsRequest, project_parts
from .project_pdf import workflow_pdf_search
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
from .project_sources import ProjectSources
from .project_sources import access as source_access
from .project_timeline import ProjectTimeline, project_timeline
from .qualification import GateRequest, gate
from .qualification_replay import Replay, replay
from .recheck import revision_recheck
from .release import Authorize
from .release import authorize as authorize_release
from .release import preflight as review_release
from .release import publish as publish_release
from .review_history import review_history
from .review_issues import ReviewIssueList
from .review_issues import issue_list as list_issues
from .revision_graph import BranchList, CreateBranch, branches, create_branch
from .revisions import (
    Materialize,
    Merge,
    Read,
    Restore,
    Sweep,
    Write,
    commit,
    explore_enclosure,
    model_schema,
    read,
)
from .robot_compare import robot_compare
from .robot_field import robot_field
from .robot_fleet import robot_hybrid_export, robot_hybrid_study
from .robot_hybrid import robot_hybrid_preview
from .robot_inputs import robot_inputs
from .robot_systems import robot_mount_check, robot_subsystems
from .robot_video import robot_video_review
from .roller_requests import roller_recovery, roller_redesign, roller_replay
from .roller_studies import roller_compare, roller_survey
from .sharing.network import grotto_project
from .sharing.service import project_share
from .sketch import SketchSolve, solve
from .sketch_chat import SketchTurn, sketch_chat, sketch_read, sketch_submit
from .sourcing_inputs import ProductKey
from .step_board import drawing_step
from .stock import parts_catalog
from .structural import ReadStructural, RunStructural, StructuralPlan
from .structural import analysis_result as read_analysis
from .structural import analysis_run as run_analysis
from .structural import case_plan as plan_analysis
from .studio.board import placement_action
from .studio.session import studio_chat, studio_control, studio_history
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
from .supplier_catalog import CatalogLock, CatalogOffer, CatalogSearch
from .supplier_catalog import catalog_lock as lock_catalog
from .supplier_catalog import catalog_offer as read_catalog_offer
from .supplier_catalog import catalog_part_get as get_catalog_part
from .supplier_catalog import catalog_search as search_catalog
from .synthesis import Synthesize, synthesize
from .thermal import RunThermal, ThermalPlan
from .thermal import thermal_case_plan as plan_thermal
from .thermal import thermal_result as read_thermal
from .thermal import thermal_run as run_thermal
from .tolerance import ToleranceEvaluate
from .tolerance import tolerance_evaluate as evaluate_tolerances
from .travel import Travel, analyze
from .video import video_inspect, video_replay, video_track
from .wiring import harness_assembly

if os.getenv("MCCAD_DESKTOP") == "1":
    from .desktop_results import DesktopServer

    server = DesktopServer(
        "mccad",
        instructions=(
            "For project work use viewer_context and project_chat_read with include_activity=true to "
            "continue the same project and branch. Share the design request and a short final result "
            "with workflow_activity_append (kind request then agent, unique IDs). Include a verified "
            "CAD handle when available. Present new CAD with desktop_present. Never copy unrelated "
            "chats, credentials or hidden reasoning. Skip posting for setup, read-only or private work."
        ),
    )
else:
    server = FastMCP("mccad")
server.tool()(workflow_pdf_search)
server.tool()(workflow_attach_registered)
server.tool()(drawing_inspect)
server.tool()(drawing_preview)
server.tool()(drawing_step)
server.tool()(sketch_submit)
server.tool()(sketch_read)
server.tool()(image_trace)
server.tool()(image_to_cad)
server.tool()(goals.goal_define)
server.tool()(goals.goal_decompose)
server.tool()(goals.system_model)
server.tool()(goals.architecture_generate)
server.tool()(goals.architecture_combine)
server.tool()(goals.flow_analyze)
server.tool()(goals.bottleneck_find)
server.tool()(goals.sensitivity_analyze)
server.tool()(goals.experiment_plan)
server.tool()(goals.design_optimize)
server.tool()(goals.decision_explain)
server.tool()(goals.decision_reconsider)
server.tool()(goals.goal_video)
server.tool()(goals.goal_layout)
server.tool()(mechanism_recognize)
server.tool()(mechanism_review)
server.tool()(mechanism_video)
server.tool()(robot_subsystems)
server.tool()(wire_assembly)
server.tool()(robot_field)
server.tool()(robot_mount_check)
server.tool()(robot_articulate)
server.tool()(robot_motion_pose)
server.tool()(robot_motion_compare)
server.tool()(roller_survey)
server.tool()(roller_replay)
server.tool()(roller_recovery)
server.tool()(roller_redesign)
server.tool()(roller_compare)
server.tool()(material_identify)
server.tool()(transfer_3d)
server.tool()(stereo_reconstruct)
server.tool()(transfer_redesign)
server.tool()(drive_redesign)
server.tool()(guide_observe)
server.tool()(guide_study)
server.tool()(video_rig)
server.tool()(video_signals)
server.tool()(video_inspect)
server.tool()(video_track)
server.tool()(video_replay)
server.tool()(robot_video_review)
server.tool()(kitbot_trial)
server.tool()(studio_chat)
server.tool()(placement_action)
server.tool()(make_action)
server.tool()(studio_history)
server.tool()(studio_control)
server.tool()(robot_hybrid_study)
server.tool()(robot_hybrid_export)
server.tool()(robot_compare)
server.tool()(robot_inputs)
server.tool()(robot_hybrid_preview)
server.tool()(joint_compare)
server.tool()(eda_route)
server.tool()(revision_recheck)
server.tool()(review_history)
server.tool()(harness_assembly)
server.tool(name="cam_sequence")(simulate_sequence)
server.tool()(profile_compose)
server.tool()(four_bar_travel)
server.tool()(agent_session_handoff)
server.tool()(harness_tree_solve)
server.tool()(four_bar_solve)


@server.tool(name="sketch_chat")
async def chat_about_sketch(request: SketchTurn) -> dict[str, object]:
    """Send ink to local ChatGPT via Codex for CAD. For answers, send continuation, answer_question (exact prompt) and text. Never applies."""
    return await asyncio.to_thread(sketch_chat, request)


@server.tool()
async def agent_session_start(request: StartSession) -> dict[str, object]:
    """Open a project-pinned review session. Returns all native CAD Chat tool names, including the plate, swerve, brief and checkpoint actions."""
    return await asyncio.to_thread(start_session, request)


@server.tool()
async def agent_session_tool(request: SessionTool) -> dict[str, object]:
    """Omit arguments to obtain an action's schema. Pass arguments to execute that scoped action. Signed options require a separate approved commit."""
    return await asyncio.to_thread(use_session, request)


@server.tool()
def catalog_search(request: CatalogSearch) -> dict[str, object]:
    """Search local supplier references by vendor, part number and description."""
    return search_catalog(request)


@server.tool()
def catalog_part_get(request: ProductKey) -> dict[str, object]:
    """Read a local supplier part reference, order units and available interface metadata."""
    return get_catalog_part(request)


@server.tool()
def catalog_offer(request: CatalogOffer) -> dict[str, object]:
    """Read a local reference or an explicitly selected authorized McMaster-Carr price response."""
    return read_catalog_offer(request)


@server.tool()
def catalog_lock(request: CatalogLock) -> dict[str, object]:
    """Preview revision-specific make, buy and stockroom assignments for accepted native parts."""
    return lock_catalog(request)


@server.tool()
async def engineering_review(request: ReviewRequest) -> dict[str, object]:
    """Compare signed CAD to its prior revision, inspect fit, electrical links, power and terrain. Record only an explicit scenario."""
    return await asyncio.to_thread(read_engineering, request)


@server.tool()
def circuit_power_budget(request: PowerCase) -> dict[str, object]:
    """Calculate a constant-current DC budget from explicit load and resistance assumptions."""
    return power_budget(request)


@server.tool(name="project_print_bed")
async def slice_print_bed(request: PrintBedRequest) -> dict[str, object]:
    """Slice selected occurrences together on one bed using local Bambu Studio defaults. Return time, material and costs, without sending to a printer."""
    return await asyncio.to_thread(project_print_bed, request)


@server.tool(name="project_production")
async def compare_production(request: ProductionRequest) -> dict[str, object]:
    """Compare make and buy scenarios at 1, 100 and 100000 assemblies. Optional occurrence filters detail only. Totals cover CAD parts in USD cents, no quotes or writes."""
    return await asyncio.to_thread(project_production, request)


@server.tool(name="project_parts")
async def estimate_project_parts(request: ProjectPartsRequest) -> dict[str, object]:
    """Read the parts and pack-price estimate for a specific CAD result. Refresh exact public vendor prices."""
    return await asyncio.to_thread(project_parts, request)


@server.tool()
def bom_generate(request: BOM) -> dict[str, object]:
    """Publish an exact occurrence BOM, make list and pack-rounded vendor worksheet for pinned CAD."""
    return generate_bom(request)


@server.tool()
def bom_compare(request: CompareBOM) -> dict[str, object]:
    """Page the quantity, geometry, sourcing, price and delivery changes between signed bills."""
    return compare_bom(request)


@server.tool()
def order_list_export(request: OrderWorksheet) -> dict[str, object]:
    """Export the vendor review worksheet from a signed BOM."""
    return export_order_worksheet(request)


@server.tool()
def artifact_register(request: RegisterCAD) -> dict[str, object]:
    """Register video, CAD, KiCad, project or evidence bytes in chunks up to 46080 bytes. Supply size and SHA-256. Omit data to query the next offset."""
    return register(request)


@server.tool()
def cad_import(request: ImportCAD) -> dict[str, object]:
    """Install a complete registered CAD upload by format, byte count and SHA-256. Report units and paged assembly data and return a signed source bundle."""
    return import_cad(request)


@server.tool()
def cad_export(request: ExportCAD) -> dict[str, object]:
    """Export an installed source or signed assembly edit as checked STEP AP242 by default or AP214. Returns a signed assembly and GLB bundle."""
    return export_cad(request)


@server.tool()
def cad_heal(request: HealCAD) -> dict[str, object]:
    """Preview a bounded solid repair or stitch a skin. Return signed changes and checked STEP."""
    return heal_cad(request)


@server.tool()
def cad_validate_exchange(request: ValidateExchange) -> dict[str, object]:
    """Reopen a signed Outpace assembly STEP in a fresh worker. Check digest, named hierarchy, exact placement, validity and shape measurements."""
    return validate_exchange(request)


@server.tool()
def assembly_review(request: AssemblyReview) -> dict[str, object]:
    """Inspect installed STEP assemblies by SHA. Page instances, transforms and validity. Request mixtape-single for the registered 971 study. Use artifact_read for STEP, GLB and reports."""
    return review(request)


@server.tool()
def assembly_edit(request: AssemblyEdit) -> dict[str, object]:
    """Preview or publish installed CAD edits, including moving or resizing a straight bore or blind rectangular pocket with corner fillets on one occurrence. Select an exact occurrence or a group ID. Publish STEP, GLB and a signed immutable revision."""
    return edit(request)


@server.tool()
def assembly_revision(request: AssemblyRevision) -> dict[str, object]:
    """Page an edited assembly by signed revision and optional occurrence or group ID."""
    return read_revision(request)


@server.tool()
def assembly_match(request: AssemblyMatch) -> dict[str, object]:
    """Compare installed STEP revisions and propose an occurrence mapping for agent approval."""
    return match(request)


@server.tool()
def assembly_tree(request: Tree) -> dict[str, object]:
    """Read a native assembly's nested occurrences, named connectors, resolved poses and mates."""
    return native_tree(request)


@server.tool()
def assembly_solve(request: Write) -> dict[str, object]:
    """Solve a native source or mate edit without building solids. Return motion coordinates or diagnostics."""
    return solve_mates(request)


@server.tool()
def subsystem_draft(request: subsystem.Draft) -> dict[str, object]:
    """Save a private subsystem version from a pinned assembly and goal. Previous continues a private draft."""
    return subsystem.save_draft(request)


@server.tool()
def subsystem_versions(request: subsystem.DraftQuery) -> dict[str, object]:
    """Read your private versions and submitted subsystems. Supply a draft to get its source."""
    return subsystem.drafts(request)


@server.tool()
def subsystem_submit(request: subsystem.Submit) -> dict[str, object]:
    """Explicitly submit or withdraw one of your own draft versions."""
    return subsystem.submit(request)


@server.tool()
def assembly_integrate(request: subsystem.Combine) -> dict[str, object]:
    """Check all submitted versions for collisions and service gaps then stage a separate review branch."""
    return subsystem.integrate(request)


@server.tool()
def assembly_candidates(request: integration.Board) -> dict[str, object]:
    """Read checked candidates and approved snapshot. Pass a candidate to see goals and owner decisions."""
    return integration.board(request)


@server.tool()
def assembly_decide(request: integration.Decision) -> dict[str, object]:
    """Accept or hold your own subsystem on the exact reviewed version with a reason."""
    return integration.change(request)


@server.tool()
def assembly_promote(request: integration.Pinned) -> dict[str, object]:
    """Approve the checked assembly only after all owners accept. Never authorizes manufacturing."""
    return integration.change(request)


@server.tool()
async def assembly_compose_preview(request: AssemblyChoice) -> dict[str, object]:
    """Combine pinned subsystem versions in a detached preview. Check fit and sampled joint motion."""
    return await compose(request)


@server.tool()
def assembly_mate_plan(request: Write) -> dict[str, object]:
    """Solve native mates and return a signed STEP and GLB preview with exact interference checks."""
    return preview(request)


@server.tool()
def assembly_verify(request: InspectAssembly) -> dict[str, object]:
    """Independently inspect a signed assembly STEP without reference CAD. Check contact groups, interference, possible axis offsets and ambiguous seats. Verify any correction against drawing or mate evidence and recheck the new preview. Read only."""
    return inspect_bundle(request)


@server.tool()
def assembly_check_fit(request: Fit) -> dict[str, object]:
    """Measure exact distances and common volume between specified pairs at one native revision."""
    return check_fit(request)


@server.tool()
def motion_case_plan(request: MotionCase) -> dict[str, object]:
    """Resolve named native mate trajectories, positive gaps and checked pairs without building CAD."""
    return plan_case(request)


@server.tool()
def motion_run(request: MotionCase) -> dict[str, object]:
    """Bound clearance between keyframes and publish a signed report, viewer trace and posed STEP."""
    return run_native_motion(request)


@server.tool()
def drawing_plan(request: Drawings) -> dict[str, object]:
    """Measure dimensions and plan review drawings from a pinned native or checked STEP revision."""
    return plan_drawing(request)


@server.tool()
def drawing_generate(request: Drawings) -> dict[str, object]:
    """Publish checked STEP, vector PDF review drawings and optional verified closed section DXF."""
    return generate_drawing(request)


@server.tool()
def material_lookup(request: LookupMaterial) -> dict[str, object]:
    """Find versioned material properties and stock references by grade, form and process."""
    return lookup_material(request)


@server.tool()
def material_assign(request: AssignMaterial) -> dict[str, object]:
    """Preview exact CAD mass and stock impact of sourcing materials on a native revision."""
    return assign_material(request)


@server.tool()
def mass_properties(request: MassProperties) -> dict[str, object]:
    """Publish placed STEP mass, center of gravity and inertia with missing density flagged."""
    return measure_mass(request)


@server.tool()
def artifact_manifest(request: BundleRef) -> dict[str, object]:
    """Read the verified inventory of a signed artifact bundle."""
    return list_artifacts(request)


@server.tool()
def fabrication_packet(request: FabricationPacket) -> dict[str, object]:
    """Combine checked CAD, drawings, stock and inspection inputs for shop review."""
    return build_packet(request)


@server.tool()
def evidence_add(request: AddEvidence) -> dict[str, object]:
    """Sign a scoped CAD inspection, measurement, supplier document or simulation record."""
    return add_evidence(request)


@server.tool()
def evidence_read(request: ReadEvidence) -> dict[str, object]:
    """Read a signed engineering record or the records and claims in a reviewed packet."""
    return read_evidence(request)


@server.tool()
def cam_setup_plan(request: CamSetup) -> dict[str, object]:
    """Pin a target STEP solid, stock, workholding, tool, limits and mill setup."""
    return plan_cam(request)


@server.tool()
def cam_simulate(request: SimulateCAM) -> dict[str, object]:
    """Sweep the tool through the pinned setup, check stock and report collisions."""
    return simulate_cam(request)


@server.tool()
def cam_post(request: PostCAM) -> dict[str, object]:
    """Release the exact simulated LinuxCNC program with a scoped reviewer signature."""
    return release_cam(request)


@server.tool()
def release_preflight(request: BundleRef) -> dict[str, object]:
    """Explain blocking shop-review evidence and return a reviewer signing challenge."""
    return review_release(request)


@server.tool()
def release_authorize(request: Authorize) -> dict[str, object]:
    """Validate an independently signed reviewer decision about this exact preflight."""
    return authorize_release(request)


@server.tool()
def release_publish(request: BundleRef) -> dict[str, object]:
    """Freeze an authorized local shop-review package and return its signed files."""
    return publish_release(request)


@server.tool()
def harness_plan(request: HarnessPlan) -> dict[str, object]:
    """Compare swept cable routes and check pin mapping, bends, and plug access."""
    return route_harness(request)


@server.tool()
def simulation_export(request: HarnessSimulation) -> dict[str, object]:
    """Export the checked harness geometry inputs and an optional ngspice-verified DC loop."""
    return export_simulation(request)


@server.tool()
def electromechanical_plan(request: ElectromechanicalPlan) -> dict[str, object]:
    """Preview one connector move with linked enclosure, bracket, harness and DC outputs."""
    return plan_electromechanical(request)


@server.tool()
def electromechanical_commit(request: BundleRef) -> dict[str, object]:
    """Accept one synchronized preview against its pinned project head."""
    return accept_electromechanical(request)


@server.tool()
def eda_import(request: ImportBoard) -> dict[str, object]:
    """Import staged KiCad bytes, extract board topology and build exact board STEP."""
    return import_board(request)


@server.tool()
def eda_design_read(request: BundleRef) -> dict[str, object]:
    """Read the footprints, pin nets, outline, drills and traces of a signed board revision."""
    return read_board(request)


@server.tool()
def eda_plan(request: BoardMove) -> dict[str, object]:
    """Translate a supported front footprint and reanchor its connected trace endpoints."""
    return plan_board(request)


@server.tool()
def eda_validate(request: ValidateBoard) -> dict[str, object]:
    """Check declared pinout and footprint side, with independent KiCad rules when requested."""
    return validate_board(request)


@server.tool()
def mcad_ecad_check(request: CheckFit) -> dict[str, object]:
    """Check PCB solids, connector envelopes, access and round mounts against a pinned CAD assembly."""
    return check_ecad(request)


@server.tool()
def eda_export(request: ExportBoard) -> dict[str, object]:
    """Export editable KiCad, board STEP, placement and net tables, plus optional fabrication review files."""
    return export_board(request)


@server.tool()
def analysis_case_plan(request: StructuralPlan) -> dict[str, object]:
    """Resolve planar faces and package a pinned STEP input for static elasticity."""
    return plan_analysis(request)


@server.tool()
def analysis_run(request: RunStructural) -> dict[str, object]:
    """Run a signed static analysis case on two meshes and publish fields and limits."""
    return run_analysis(request)


@server.tool()
def analysis_result(request: ReadStructural) -> dict[str, object]:
    """Read checked static analysis metrics, convergence and field artifact names."""
    return read_analysis(request)


@server.tool()
def thermal_case_plan(request: ThermalPlan) -> dict[str, object]:
    """Pin real CAD faces, conductivity, heating and cooling for steady conduction."""
    return plan_thermal(request)


@server.tool()
def thermal_run(request: RunThermal) -> dict[str, object]:
    """Solve the signed thermal case on two meshes and export temperatures and heat flux."""
    return run_thermal(request)


@server.tool()
def thermal_result(request: BundleRef) -> dict[str, object]:
    """Read revision-pinned temperatures, heat balance, convergence and field files."""
    return read_thermal(request)


@server.tool()
def joint_check(request: JointCase) -> dict[str, object]:
    """Check bolt fit, static loads and degradation on a pinned CAD assembly."""
    return run_joint_check(request)


@server.tool()
def assembly_layout(request: AssemblyLayout) -> dict[str, object]:
    """Store explicit joints and keep-outs with sampled pose evidence in a signed bundle."""
    return layout(request)


@server.tool()
def assembly_sweep(request: ContinuousSweep) -> dict[str, object]:
    """Test continuous swept CAD envelopes for imported parts or groups against keep-outs."""
    return sweep_joints(request)


@server.tool()
def assembly_job_start(request: SubmitJob) -> dict[str, object]:
    """Queue a deduplicated, cancellable assembly edit with a stable job ID."""
    return submit(request)


@server.tool()
def assembly_job_query(request: Job) -> dict[str, object]:
    """Read the job stage and retrieve the resulting immutable assembly handle."""
    return assembly_status(request)


@server.tool()
def assembly_job_cancel(request: Job) -> dict[str, object]:
    """Request cancellation of a queued or running edit."""
    return cancel(request)


@server.tool()
def qualification_gate(request: GateRequest) -> dict[str, object]:
    """Return the release decision and missing or invalid evidence for a CAD revision."""
    return gate(request)


@server.tool()
def qualification_replay(request: Replay) -> dict[str, object]:
    """Run a Mixtape tray simulation with CAD-linked contact evidence and signed trace artifacts."""
    return replay(request)


@server.tool()
def equipment_catalog() -> dict[str, object]:
    """List WCP swerve kits, equipment, sheet stock, fasteners, blind rivet strengths, price observations and sources."""
    return parts_catalog()


@server.tool()
def design_synthesize(request: Synthesize) -> dict[str, object]:
    """Design supports, enclosures, equipment plates, instruments, risers, plates, riveted joints, swinging covers or a WCP X2 drive base.
    For swerve_base.v1 get STEP, drill DXFs, shop PDF, vendor BOM and drive constants.
    For swerve_robot.v1, supply a cargo envelope and weight to size a fitted robot and payload platform.
    width_in and depth_in are maximum frame dimensions for the robot search.
    The robot bundle adds a review GLB, payload machining drawings and loads.
    Set outfit=true and max_mass_g=32000 for a fitted base with battery, removable pan, controls, wiring plan and bumpers.
    Set include_vendor_step to add the detailed four-module assembly on a provisioned server.
    Supply engineering limits. Use screen_only for a dry run. A selected trial creates
    an editable revision and a signed bundle. Use artifact_read to retrieve its files.
    Optional service checks plate bending and connection loss for mounted equipment and instruments.
    Set base to the current revision when changing an existing project.
    """
    return synthesize(request)


@server.tool()
def study_define(request: StudyDefinition) -> dict[str, object]:
    """Sign a study for a registered family or native_grid.v1 templates. Screen up to 16,384 plans and schedule up to 1,024 exact checks. Use coverage to spread the budget over architectures and dimensions."""
    return define_study(request)


@server.tool()
def study_submit(request: SubmitStudy) -> dict[str, object]:
    """Queue a signed design study. Equivalent submissions of the same definition return one job."""
    return submit_study(request)


@server.tool()
def study_results(request: StudyPage) -> dict[str, object]:
    """Page screened and exact candidates, failure reasons and tradeoffs. Use verified_frontier for nondominated designs among passing checks."""
    return read_study(request)


@server.tool()
def study_materialize(request: MaterializeCandidate) -> dict[str, object]:
    """Open a change preview for an exactly checked study candidate. Use change_commit to accept it."""
    return materialize_study(request)


@server.tool()
def job_status(request: Job) -> dict[str, object]:
    """Read the latest status and immutable result handle for a design study job."""
    return read_study_job(request)


@server.tool()
def job_list(request: JobList) -> dict[str, object]:
    """Page design study jobs in the current workspace."""
    return list_study_jobs(request)


@server.tool()
def job_events(request: JobEvents) -> dict[str, object]:
    """Read ordered design study events and exact evidence checkpoints from a cursor."""
    return read_job_events(request)


@server.tool()
def job_cancel(request: Job) -> dict[str, object]:
    """Cancel a queued or running design study and retain completed checkpoints."""
    return cancel_study(request)


@server.tool()
def job_retry(request: RetryStudy) -> dict[str, object]:
    """Resume a failed or cancelled study using completed checks and an explicit exact-trial budget."""
    return retry_study(request)


@server.tool()
def catalog_list() -> dict[str, object]:
    """Return the synthetic stock and electronics available for the carrier."""
    return catalog()


@server.tool()
def study_screen(request: Request) -> dict[str, object]:
    """Screen carrier designs. Use {"study":{}} for defaults. Shows up to 25 front members."""
    return explore(request)


@server.tool()
def candidate_build(request: Build) -> dict[str, object]:
    """Write to MCCAD_OUT/<run> or out/<run>. Omit candidate_id for lightest feasible."""
    return build(request)


@server.tool()
def design_inspect(request: Inspect) -> dict[str, object]:
    """Check readings with uncertainty bounds against inspection.json on a signed design.
    Use a sample ID and disclose simulated or physical origin. Does not release hardware."""
    return inspect(request)


@server.tool()
def design_motion(request: Travel) -> dict[str, object]:
    """Check hinge or slide travel on an immutable revision. Supply a moving frame or
    occurrence IDs and a world-space axis. Returns signed STEP poses, clearance
    evidence and a MuJoCo model. Inspect motion.status before using the design."""
    return analyze(request)


@server.tool(name="workflow_activity_append")
def append_workflow_activity(request: WorkflowActivity) -> dict[str, object]:
    """Show an external agent's project update beside the in-app conversation with optional linked CAD."""
    return workflow_activity(request)


@server.tool(name="project_timeline")
def read_project_timeline(request: ProjectTimeline) -> dict[str, object]:
    """Read the project steps, CAD options, accepted revisions, and branch head."""
    return project_timeline(request)


@server.tool(name="workflow_focus")
def focus_workflow_panel(request: WorkflowFocus) -> dict[str, object]:
    """Open a view in the active project and branch. Use files or library for projects, make for
    the build guide and exports for fabrication files. Use environment for limits, options for
    alternatives and design for CAD. Include concept and review_version with design to save a
    selection. Selection does not generate or approve CAD."""
    return workflow_focus(request)


@server.tool(name="workflow_decision")
def update_workflow_decision(request: WorkflowDecision) -> dict[str, object]:
    """Ask one decision after publishing a signed draft, or record the user's answer."""
    return workflow_decision(request)


@server.tool(name="workflow_read")
def project_workflow(request: WorkflowProject) -> dict[str, object]:
    """Read the project brief, its sources and all design review tabs."""
    return workflow_read(request)


@server.tool(name="workflow_save_notes")
def save_workflow_notes(request: WorkflowNotes) -> dict[str, object]:
    """Save free-form design notes against a pinned brief version."""
    return workflow_save_notes(request)


@server.tool(name="workflow_attach")
def attach_workflow_file(request: AttachmentUpload) -> dict[str, object]:
    """Upload a PDF, DOCX, text, Markdown, PNG or JPEG project reference as base64."""
    return workflow_attach(request)


@server.tool(name="workflow_attachment_read")
def read_workflow_file(request: AttachmentRead) -> dict[str, object]:
    """Download a byte range from a saved reference belonging to this project."""
    return workflow_attachment_read(request)


@server.tool(name="workflow_attachment_remove")
def remove_workflow_file(request: AttachmentRemove) -> dict[str, object]:
    """Detach a file from a project brief."""
    return workflow_attachment_remove(request)


@server.tool(name="workflow_analyze")
async def analyze_workflow(request: WorkflowProject) -> dict[str, object]:
    """Use the signed-in local ChatGPT agent to structure the brief and its attached references."""
    return await asyncio.to_thread(workflow_analyze, request)


@server.tool(name="workflow_save_review")
def save_workflow_review(request: WorkflowReviewWrite) -> dict[str, object]:
    """Save structured requirements, manufacturing and validation plans for the named concepts."""
    return workflow_save_review(request)


@server.tool(name="workflow_link_evidence")
def link_workflow_evidence(request: WorkflowEvidence) -> dict[str, object]:
    """Attach a signed CAD preview or export from this project to a design concept."""
    return workflow_link_evidence(request)


@server.tool()
def design_schema() -> dict[str, object]:
    """Read the model.v1 JSON Schema for arbitrary feature and occurrence graphs."""
    return model_schema()


@server.tool()
def sketch_solve(request: SketchSolve) -> dict[str, object]:
    """Solve an XY rectangle, circle or closed line-and-arc path. Return free coordinates, conflicting constraints or an editable extrusion feature in mm."""
    return solve(request)


@server.tool()
def workspace_capabilities(request: WorkspaceCapabilities) -> dict[str, object]:
    """Discover callable workspace tools, units, exchange formats and compiler availability."""
    return capabilities(request)


@server.tool()
def project_create(request: ProjectCreate) -> dict[str, object]:
    """Create a genuinely blank native project with optional initial design intent."""
    return create_project(request)


@server.tool()
def project_configure(request: ProjectConfigure) -> dict[str, object]:
    """Preview project settings, named parameters and configuration geometry. Approve with change_commit."""
    return configure_project(request)


@server.tool()
def requirements_read(request: Read) -> dict[str, object]:
    """Read requirements and interfaces at a pinned native project revision."""
    return read_requirements(request)


@server.tool()
def requirements_update(request: RequirementEdits) -> dict[str, object]:
    """Stage additions, edits or removals by requirement ID. Approve with change_commit."""
    return update_requirements(request)


@server.tool()
def project_list(request: ProjectList) -> dict[str, object]:
    """Page native projects and their current heads in this workspace."""
    return projects(request)


@server.tool()
def project_open(request: Read) -> dict[str, object]:
    """Read a pinned native project revision and its title, intent, requirements and interfaces."""
    return open_native_project(request)


@server.tool()
def project_bundle(request: Read) -> dict[str, object]:
    """Export a pinned native project and its ancestry as a signed .mccad file."""
    return export_native_project(request)


@server.tool()
def project_import(request: ImportProject) -> dict[str, object]:
    """Restore a registered .mccad upload. Use a new project name to copy it or a new branch on the common project to combine offline edits."""
    return import_project(request)


@server.tool()
def project_clone(request: CloneProject) -> dict[str, object]:
    """Clone a pinned project and its ancestry to a different name in this workspace."""
    return clone_native_project(request)


@server.tool()
def revision_list(request: RevisionList) -> dict[str, object]:
    """Page newest-first history. Pin the returned revision when requesting another page."""
    return history(request)


@server.tool()
def revision_diff(request: RevisionDiff) -> dict[str, object]:
    """Compare design intent and dependency fingerprints for two exact native revisions."""
    return difference(request)


@server.tool()
def revision_branch_list(request: BranchList) -> dict[str, object]:
    """List the main head and named branch heads in this native project."""
    return branches(request)


@server.tool()
def revision_branch(request: CreateBranch) -> dict[str, object]:
    """Start a branch from an exact native revision without changing another branch."""
    return create_branch(request)


@server.tool()
def revision_merge_preview(request: Merge) -> dict[str, object]:
    """Combine two pinned branch heads, returning field conflicts or a signed exact CAD preview."""
    return preview_merge(request)


@server.tool()
def revision_restore(request: Restore) -> dict[str, object]:
    """Preview older source and metadata as a new revision. Apply the approved preview with change_commit."""
    return preview(request)


@server.tool()
def revision_write(request: Write) -> dict[str, object]:
    """Create or edit a project. Submit a source, typed operations or metadata with a key and expected base."""
    return commit(request)


@server.tool()
def geometry_query(request: GeometryQuery) -> dict[str, object]:
    """Resolve exact revision-pinned occurrences, faces, edges, vertices and named datums."""
    return query_geometry(request)


@server.tool()
def geometry_measure(request: GeometryMeasure) -> dict[str, object]:
    """Measure trimmed CAD distance, analytic angle or radius, axis offset and exact bounds."""
    return measure_geometry(request)


@server.tool()
def tolerance_evaluate(request: ToleranceEvaluate) -> dict[str, object]:
    """Evaluate revision-pinned dimension chains, worst-case limits and stated process uncertainty."""
    return evaluate_tolerances(request)


@server.tool()
def reference_resolve(request: ReferenceResolve) -> dict[str, object]:
    """Carry a pinned reference forward or return explicit candidates for review."""
    return resolve_reference(request)


@server.tool()
def model_tree(request: ModelTree) -> dict[str, object]:
    """Page the native revision's stable feature, step, part and occurrence IDs and dependencies."""
    return page_tree(request)


@server.tool()
def feature_plan(request: Write) -> dict[str, object]:
    """Compile a proposed edit and report dependency errors or the affected IDs before exact preview."""
    return compile_feature_plan(request)


@server.tool()
def design_iteration_preview(request: DesignCheckpoint) -> dict[str, object]:
    """Publish a wireframe, placement or fit checkpoint with measured evidence. A checkpoint cannot advance the project."""
    return checkpoint(request)


@server.tool()
def design_review_preview(request: DesignReview) -> dict[str, object]:
    """Check a final proposal against the supplied brief and criteria. Return readiness and an exact signed STEP preview."""
    return review_design(request)


@server.tool()
def design_preview_read(request: BundleRef) -> dict[str, object]:
    """Read signed checkpoint or final-preview source, evidence, placement changes and file hashes."""
    return read_design_preview(request)


@server.tool()
def project_chat_list(request: ProjectChatList) -> dict[str, object]:
    """List local project conversations, including empty Mac drafts, in this workspace."""
    return list_project_chats(request)


@server.tool()
def simulator_catalog(include_research: bool = False) -> dict[str, object]:
    """List optional simulation modules, reviewed versions, availability and limits."""
    return simulator_modules.catalog(include_research=include_research)


@server.tool()
def run_simulator(request: simulator_modules.Simulation) -> dict[str, object]:
    """Run a local numeric solver. Set allow_download only for a user-authorized pinned module installation."""
    return simulator_modules.run_case(request.case, request.allow_download)


@server.tool()
def project_sources(request: ProjectSources) -> dict[str, object]:
    """Use read-only connections authorized in Outpace for this project and branch. List sources, browse a relative folder, read an untrusted document or stage CAD (including single .step.zip and .stp.zip files) for cad_import. Omit path for single files. No arbitrary URLs, paths, grants or writes to originals."""
    return source_access(request, request)


@server.tool()
def project_handoff(request: ProjectHandoff) -> dict[str, object]:
    """Read one task handed off by the user in Outpace. Call again with reply to return the result to its original thread. Do not infer the active project."""
    return handle_handoff(request)


@server.tool()
def project_chat_read(request: ProjectChatRead) -> dict[str, object]:
    """Read saved messages and CAD checkpoints. Set include_activity for desktop result links and cross-posts in chat order. Optionally filter by topic."""
    return read_project_chat(request)


@server.tool()
def project_chat_progress(request: WorkflowProject) -> dict[str, object]:
    """Show recent public tool activity and elapsed timestamps for this project's latest chat."""
    from .chat_progress import read_progress

    return read_progress(request)


@server.tool()
def change_preview(request: Write) -> dict[str, object]:
    """Build exact STEP and GLB for a proposed source or typed change without advancing project head. Returns clashes and a signed preview."""
    return preview(request)


@server.tool()
def change_commit(request: Accept) -> dict[str, object]:
    """Commit a selected passing preview by its signed handle, project and proposed revision. Reject a stale base or any solid clash."""
    return accept(request)


@server.tool()
def revision_read(request: Read) -> dict[str, object]:
    """Read current head or a historical revision, including its normalized source."""
    return read(request)


@server.tool()
def enclosure_sweep(request: Sweep) -> dict[str, object]:
    """Compare mass and surface temperature on a bounded grid without changing the project."""
    return explore_enclosure(request)


@server.tool()
def revision_build(request: Materialize) -> dict[str, object]:
    """Regenerate one pinned revision. Return evidence, file hashes and a signed handle."""
    return materialize(request)


@server.tool()
def issue_list(request: ReviewIssueList) -> dict[str, object]:
    """Read categorized issues and stable occurrence links from a signed CAD review."""
    return list_issues(request)


@server.tool()
def artifact_read(request: Artifact) -> dict[str, object]:
    """Read a bounded base64 chunk of a signed build artifact. Follow next_offset to EOF."""
    return artifact(request)


server.tool()(grotto_project)
server.tool()(project_share)

if os.getenv("MCCAD_DESKTOP") == "1":
    from .chat_iterations import project_chat_preview
    from .desktop_bridge import desktop_context, desktop_present, viewer_measure_selection
    from .review_export import project_chat_artifact, project_chat_motion, project_review_export

    server.tool()(project_chat_preview)
    server.tool()(project_chat_artifact)
    server.tool()(project_chat_motion)
    server.tool()(project_review_export)
    server.tool()(desktop_context)
    server.tool()(desktop_present)
    server.tool()(viewer_measure_selection)
    from .first_run import outpace_connect
    from .goal_compare import viewer_goal_compare
    from .guide_plate import prepare_make_plate, prepare_print_step
    from .make_guide import make_guide_read, viewer_cad_version, viewer_make_guide
    from .manufacture import export_manufacturing_files
    from .path_contact import viewer_path_compare
    from .viewer import (
        viewer_compare,
        viewer_context,
        viewer_design_preview,
        viewer_files,
        viewer_highlight,
        viewer_libraries,
        viewer_open,
        viewer_production,
        viewer_set_view,
    )
    from .workshop import prepare_make_layout, workshop_read, workshop_save

    for viewer_tool in (
        outpace_connect,
        workshop_read,
        workshop_save,
        prepare_make_layout,
        make_guide_read,
        prepare_print_step,
        prepare_make_plate,
        export_manufacturing_files,
        viewer_cad_version,
        viewer_make_guide,
        viewer_goal_compare,
        viewer_path_compare,
        viewer_open,
        viewer_context,
        viewer_design_preview,
        viewer_production,
        viewer_files,
        viewer_libraries,
        viewer_highlight,
        viewer_compare,
        viewer_set_view,
    ):
        server.tool()(viewer_tool)


if __name__ == "__main__":
    server.run(transport="stdio")
