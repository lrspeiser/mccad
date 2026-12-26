"""Typed, non-committing chat adapters. Never forward arbitrary workspace commands."""

import json
import time
from typing import Annotated

from pydantic import Field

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
from .assembly_jobs import Job, status_path
from .cad_ingest import ImportCAD, import_cad
from .cam import setup_plan, simulate_cam
from .cam_inputs import CamSetup, SimulateCAM
from .cam_sequence import CamSequence, simulate_sequence
from .circuit_review import PowerCase, power_budget
from .design_search import (
    MaterializeCandidate,
    StudyDefinition,
    StudyPage,
    candidate_write,
    handles,
    read_definition,
)
from .design_search import study_define as define
from .design_search import study_results as results
from .eda import (
    eda_design_read,
    eda_export,
    eda_import,
    eda_plan,
    eda_validate,
)
from .electrical import AssemblyWiring
from .electrical import wire_assembly as wire_import
from .fastener_options import CompareFasteners
from .fastener_options import joint_compare as compare_fasteners
from .harness_tree import harness_tree_solve
from .imports import AssemblyReview, review
from .linkage import four_bar_solve
from .linkage_travel import four_bar_travel
from .native_assembly import Fit, check_fit
from .packages import verified_manifest
from .pcb_route import eda_route
from .picture import ImageDesign, ImagePreview, prepare_image
from .picture import image_trace as trace
from .profiles import profile_compose
from .recheck import Recheck
from .recheck import revision_recheck as recheck
from .review_history import ReviewHistory
from .review_history import review_history as list_reviews
from .robot_compare import RobotComparison
from .robot_compare import robot_compare as compare_robots
from .robot_hybrid import RobotHybrid, hybrid_command
from .robot_inputs import RobotHistory
from .robot_inputs import robot_inputs as list_robots
from .study_jobs import JobEvents, RetryStudy, SubmitStudy, cancel, retry, status, submit
from .study_jobs import job_events as events
from .wiring import HarnessAssembly
from .wiring import harness_assembly as route_wires

EXTRA_LABELS = {
    "joint_compare": "Checking fastener substitutes and supplier terms",
    "eda_route": "Routing front copper between named KiCad pads",
    "image_trace": "Tracing editable features from a project picture or drawing",
    "image_to_cad": "Building STEP and checking its projection against the reference",
    "robot_compare": "Comparing robot hardware and hybrid candidates",
    "robot_inputs": "Reading stored robot designs and identifying swappable groups",
    "robot_hybrid_preview": "Rebuilding a tested hybrid as an editable design",
    "harness_assembly": "Checking branch pin maps, swept cables, moving equipment and voltage drop",
    "review_history": "Finding previous checks on this revision",
    "revision_recheck": "Rebuilding revision evidence and identifying stale checks",
    "profile_compose": "Composing editable through cuts and pocket loops",
    "four_bar_travel": "Checking continuous linkage travel and pivot interference",
    "harness_tree_solve": "Checking shared supply and return conductors",
    "four_bar_solve": "Solving four-bar linkage poses",
    "study_define": "Pinning candidate limits and objectives",
    "study_submit": "Starting a design study",
    "study_results": "Comparing alternatives and exact checks",
    "study_materialize": "Rebuilding the selected alternative",
    "job_status": "Checking study progress",
    "job_events": "Reading completed trials",
    "job_cancel": "Stopping the design study",
    "job_retry": "Resuming the remaining trials",
    "circuit_power_budget": "Calculating DC voltages and losses",
    "assembly_check_fit": "Measuring exact component gaps",
    "cam_sequence": "Carrying remaining stock through indexed machining setups",
    "cam_setup_plan": "Planning a machining setup",
    "cam_simulate": "Checking stock and tool clearance",
    "cad_import": "Reading registered CAD",
    "cad_export": "Checking STEP export",
    "cad_validate_exchange": "Verifying reopened solids",
    "assembly_edit": "Checking an imported assembly edit",
    "wire_assembly": "Looking up connectors and routing the imported assembly",
    "assembly_review": "Inspecting imported occurrences",
    "assembly_revision": "Reading the saved assembly revision",
    "eda_import": "Opening the registered KiCad files",
    "eda_plan": "Checking a board change",
    "eda_validate": "Validating board connections",
    "eda_design_read": "Reading PCB geometry and pin nets",
    "eda_export": "Generating board review files",
}


def register(server, context, check_native, stage, record_import):
    def pin(definition):
        if (definition.project, definition.branch, definition.base) != (
            context.project,
            context.branch,
            context.base,
        ):
            raise ValueError("Choose the study on this project, branch and accepted base")

    def check_job(request):
        source = status_path(request.job) / "study-request.json"
        if not source.is_file():
            raise ValueError("Choose an existing study job")
        pin(read_definition(json.loads(source.read_bytes())["definition"])[0])

    @server.tool()
    def study_define(request: StudyDefinition) -> dict[str, object]:
        """Set a bounded study of a registered design family on this exact project, branch and base. Calling study_submit starts the job."""
        pin(request)
        return define(request)

    @server.tool()
    def study_submit(request: SubmitStudy) -> dict[str, object]:
        """Start a durable study. It continues after chat exits until completed or explicitly stopped with job_cancel."""
        pin(read_definition(request.definition)[0])
        return submit(request)

    @server.tool()
    def job_status(
        request: Job, wait_s: Annotated[int, Field(ge=0, le=30)] = 0
    ) -> dict[str, object]:
        """Poll an attached study, optionally waiting up to 30 seconds. Returns a handle to inspect exact trials."""
        check_job(request)
        deadline = time.monotonic() + wait_s
        while True:
            data = status(request)
            if data["state"] not in ("queued", "running") or time.monotonic() >= deadline:
                if "result" in data:
                    summary = data["result"]["study"]
                    summary.pop("planned_trials", None)
                    summary.pop("verified_frontier", None)
                return data
            time.sleep(0.4)

    @server.tool()
    def job_events(request: JobEvents) -> dict[str, object]:
        """Read paginated progress and exact-trial checkpoints from this study."""
        check_job(request)
        return events(request.model_copy(update={"limit": min(request.limit, 6)}))

    @server.tool()
    def job_cancel(request: Job) -> dict[str, object]:
        """Stop an attached study if requested, keeping completed checkpoints."""
        check_job(request)
        return cancel(request)

    @server.tool()
    def job_retry(request: RetryStudy) -> dict[str, object]:
        """Retry an incomplete study with an explicit remaining budget."""
        check_job(request)
        return retry(request)

    @server.tool()
    def study_results(request: StudyPage) -> dict[str, object]:
        """Compare up to six rows per page, including verified, verified_frontier, pareto, all or rejected."""
        _, m, *_ = verified_manifest(request.handle)
        if (m.get("project"), m.get("branch")) != (context.project, context.branch):
            raise ValueError("Use this project's study result")
        pin(read_definition(handles(m["definition"]))[0])
        data = results(request.model_copy(update={"limit": min(request.limit, 6)}))
        data["study"].pop("planned_trials", None)
        data["study"].pop("verified_frontier", None)
        return data

    @server.tool()
    def study_materialize(request: MaterializeCandidate, label: str) -> dict[str, object]:
        """Stage a passing exact candidate as a checked chat option. A new revision still requires approval."""
        return stage(candidate_write(request), label)

    @server.tool()
    def circuit_power_budget(request: PowerCase) -> dict[str, object]:
        """Evaluate a standalone DC case with explicit shared and branch resistances."""
        return power_budget(request)

    @server.tool()
    def joint_compare(request: CompareFasteners) -> dict[str, object]:
        """Compare fastener grade and thread options on the same accepted joint with explicit supplier offers."""
        check_native(request)
        return compare_fasteners(request)

    def picture_scope(request):
        if (request.project, request.branch) != (context.project, context.branch):
            raise ValueError("Use this project's references only")

    @server.tool()
    def image_trace(request: ImageDesign) -> dict[str, object]:
        """Trace a PNG, JPEG or closed drawing in this brief to editable CAD. Read attachment IDs with read_project_workflow."""
        picture_scope(request)
        return trace(request)

    @server.tool()
    def image_to_cad(request: ImagePreview) -> dict[str, object]:
        """Stage an editable option from an attachment or closed drawing. For complex products supply your proposed custom.v1 geometry and select the reference projection."""
        picture_scope(request)
        command, reference = prepare_image(request)
        return stage(command, "Picture reconstruction", picture_reference=reference)

    @server.tool()
    def robot_hybrid_preview(request: RobotHybrid) -> dict[str, object]:
        """Stage a passing hybrid carrying a verified source_file as an editable option on this project."""
        picture_scope(request)
        return stage(hybrid_command(request), "Tested robot hybrid")

    @server.tool()
    def robot_inputs(request: RobotHistory) -> dict[str, object]:
        """Read candidate history and proposed robot_compare inputs for this project. Pin the active revision."""
        picture_scope(request)
        if not context.base or request.revision not in (None, context.base):
            raise ValueError("Use the attached revision")
        return list_robots(request.model_copy(update={"revision": context.base}))

    @server.tool()
    def robot_compare(request: RobotComparison) -> dict[str, object]:
        """Compare accepted native revisions of this project, including the current head. Use explicit assumptions, named occurrences and aligned module interfaces to try hybrids."""
        picture_scope(request)
        for robot in request.robots:
            if robot.source.kind != "native" or (robot.source.project, robot.source.branch) != (
                context.project,
                context.branch,
            ):
                raise ValueError("Compare native revisions of the attached project and branch")
        if context.base not in [robot.source.revision for robot in request.robots]:
            raise ValueError("Include the attached revision")
        from .desktop_bridge import Present, desktop_present

        result = compare_robots(request)
        desktop_present(Present(handle=result["handle"]))
        return result

    @server.tool()
    def review_history(request: ReviewHistory) -> dict[str, object]:
        """Find signed reviews, checked edits and rejected designs attached to this accepted revision."""
        if not context.base or (request.project, request.branch, request.revision) != (
            context.project,
            context.branch,
            context.base,
        ):
            raise ValueError("Choose the attached accepted revision")
        return list_reviews(request)

    @server.tool()
    def harness_assembly(request: HarnessAssembly) -> dict[str, object]:
        """Verify a paired DC wiring tree against the attached accepted assembly and publish cable STEP, viewer, travel evidence and cut lengths."""
        if not context.base or (request.project, request.branch, request.revision) != (
            context.project,
            context.branch,
            context.base,
        ):
            raise ValueError("Choose the attached accepted revision")
        return route_wires(request)

    @server.tool()
    def revision_recheck(request: Recheck) -> dict[str, object]:
        """Rebuild the attached accepted revision with fresh drawings, BOM, clearances, optional indexed machining and circuit checks."""
        if not context.base or (request.project, request.branch, request.revision) != (
            context.project,
            context.branch,
            context.base,
        ):
            raise ValueError("Choose the attached accepted revision")
        return recheck(request)

    @server.tool()
    def assembly_check_fit(request: Fit) -> dict[str, object]:
        """Measure the gaps of specified occurrence pairs at the attached accepted revision."""
        if not context.base or (request.project, request.branch, request.revision) != (
            context.project,
            context.branch,
            context.base,
        ):
            raise ValueError("Choose the attached accepted revision")
        return check_fit(request)

    @server.tool()
    def cam_sequence(request: CamSequence) -> dict[str, object]:
        """Check indexed three-axis setups with the same actual residual stock and signed CAD revision. No posting."""
        check_native(request)
        return simulate_sequence(request)

    @server.tool()
    def cam_setup_plan(request: CamSetup) -> dict[str, object]:
        """Stage a machining setup on the accepted solid, without posting machine code."""
        check_native(request)
        return setup_plan(request)

    @server.tool()
    def cam_simulate(request: SimulateCAM) -> dict[str, object]:
        """Simulate stock removal for a setup on this accepted solid."""
        source = verified_manifest(request.setup)[1].get("source")
        if (
            not context.base
            or not isinstance(source, dict)
            or (source.get("project"), source.get("branch"), source.get("revision"))
            != (context.project, context.branch, context.base)
        ):
            raise ValueError("Select a setup for the attached CAD revision")
        return simulate_cam(request)

    # Imported models are immutable, addressed by an explicit upload digest
    # or signed capability. Never expose filesystem paths or publishing authority.
    @server.tool()
    def cad_import(request: ImportCAD) -> dict[str, object]:
        """Read a registered STEP, BREP or IGES asset by digest, format and byte count. For a connected file, use this handle in geometry_query and geometry_measure during this turn."""
        result = import_cad(request)
        record_import(result)
        return result

    @server.tool()
    def assembly_review(request: AssemblyReview) -> dict[str, object]:
        """Page the occurrences and transforms of an installed STEP, BREP or IGES asset."""
        return review(request)

    @server.tool()
    def wire_assembly(request: AssemblyWiring) -> dict[str, object]:
        """Use an imported digest or saved assembly handle. Use harness for pin CAD, schematic and motion with declared nets or inferred candidates. Review only."""
        return wire_import(request)

    @server.tool()
    def assembly_edit(request: AssemblyEdit) -> dict[str, object]:
        """Preview changes to imported geometry. With preview=false create a separate immutable STEP variant, leaving the original and native project unchanged."""
        return edit(request)

    @server.tool()
    def assembly_revision(request: AssemblyRevision) -> dict[str, object]:
        """Read a saved STEP variant by its signed revision handle."""
        return read_revision(request)

    @server.tool()
    def cad_export(request: ExportCAD) -> dict[str, object]:
        """Export a separate checked AP242 or AP214 STEP from installed CAD."""
        return export_cad(request)

    @server.tool()
    def cad_validate_exchange(request: ValidateExchange) -> dict[str, object]:
        """Reopen the exported STEP to inspect validity and identity."""
        return validate_exchange(request)

    for action in (
        eda_import,
        harness_tree_solve,
        four_bar_travel,
        profile_compose,
        eda_route,
        four_bar_solve,
        eda_design_read,
        eda_plan,
        eda_validate,
        eda_export,
    ):
        server.tool(description=EXTRA_LABELS[action.__name__])(action)
