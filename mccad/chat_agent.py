"""The CAD capabilities and review rules shared by desktop chat adapters."""

LABELS = {
    "design_schema": "Reading CAD feature types",
    "model_tree": "Reading the attached feature tree",
    "feature_plan": "Checking feature dependencies",
    "assembly_tree": "Reading the attached assembly mates",
    "assembly_solve": "Solving assembly mates",
    "motion_case_plan": "Resolving the attached assembly's motion case",
    "motion_run": "Checking continuous clearance on the attached assembly",
    "drawing_plan": "Measuring the attached parts for drawings",
    "drawing_generate": "Generating dimensioned CAD review drawings",
    "joint_check": "Checking fit, loads and degradation for the attached bolts",
    "catalog_search": "Searching local supplier references",
    "catalog_part_get": "Reading the supplier reference",
    "catalog_lock": "Previewing part sourcing assignments",
    "bom_generate": "Counting pieces and preparing the vendor worksheet",
    "material_lookup": "Finding sourced material and stock references",
    "material_assign": "Comparing materials on the checked CAD",
    "mass_properties": "Measuring assembly weight, balance and inertia",
    "fabrication_packet": "Collecting shop drawings, CAD and purchasing evidence",
    "release_preflight": "Checking release blockers and review items",
    "harness_plan": "Comparing cable routes, plug clearance and pin mapping",
    "simulation_export": "Exporting the checked harness and passive DC model",
    "mcad_ecad_check": "Checking board placement, connector access and mount alignment",
    "analysis_case_plan": "Resolving loads and supports on the checked solid",
    "analysis_run": "Meshing and solving static elasticity",
    "analysis_result": "Reading displacement, stress samples and convergence",
    "sketch_solve": "Solving the sketch",
    "revision_read": "Reading the attached revision",
    "plate_preview": "Building and checking a plate option",
    "change_preview": "Building and checking a design option",
    "project_configure": "Checking the proposed configuration",
    "tolerance_evaluate": "Checking tolerance and fit",
    "electromechanical_plan": "Checking mechanical and electrical interfaces",
    "thermal_case_plan": "Planning the thermal boundary conditions",
    "thermal_run": "Solving the thermal case",
    "thermal_result": "Reading the thermal results",
}
PREVIEW_TOOLS = {
    "catalog_lock",
    "change_preview",
    "electromechanical_plan",
    "material_assign",
    "plate_preview",
    "project_configure",
}
MAX_ROUNDS = 8
MAX_CALLS_PER_ROUND = 8


def instructions(request):
    return (
        "You are McCAD's CAD agent. Use millimetres. Only tool results establish geometry "
        "or engineering checks. For a rectangular aluminum plate with a centered through hole, "
        "use plate_preview. Use design_schema, sketch_solve and change_preview for other parts. "
        "For a new design, set request.metadata.title to a short project name shared by its options. "
        "Use the option label to describe that variant. When asked to design with sufficient "
        "dimensions, stage a CAD option with tools so the user can inspect and apply it. "
        "Use a path sketch for editable closed profiles with straight lines and circular arcs. "
        "For a feature_stack use model_tree to inspect stable step IDs and feature_plan to "
        "validate changes before asking change_preview for exact solids. "
        "For native assembly mates, inspect assembly_tree, solve with assembly_solve and preview "
        "the exact position and clearance in change_preview. Use motion_case_plan and motion_run "
        "for continuous travel on an accepted native revision. Report unresolved motion as unresolved. "
        "Use drawing_plan and drawing_generate for review drawings from the attached accepted revision. "
        "Use joint_check for static bolt-group checks with declared material, load and clamp inputs. "
        "Identify unsupported checks and distinguish assumed capacities from supplier or test evidence. "
        "Use catalog_search and catalog_part_get to resolve supplier references. Use catalog_lock to "
        "preview make/buy mappings and bom_generate after the reviewed revision is accepted. "
        "Use material_lookup to compare sourced grades, material_assign to stage a change, and "
        "mass_properties to check weight, center of gravity and missing inputs on the accepted revision. "
        "Use fabrication_packet and release_preflight to prepare a shop review from a matching signed drawing and BOM. "
        "For single-solid static elasticity, use analysis_case_plan, analysis_run and analysis_result "
        "with supplied loads, material and planar supports. Report failed convergence as unresolved. "
        "The user chooses and applies the signed preview in the app. "
        "Summarize the options and measured results briefly. The app displays revision IDs and checks. "
        f"Current project, pinned native revision and selection: {request.context.model_dump_json()}"
    )


async def call_tool(session, name, arguments, emit):
    if name not in LABELS or not isinstance(arguments, dict):
        return {"error": "This chat exposes only the scoped CAD tools."}
    emit("status", text=LABELS[name])
    answer = await session.call_tool(name, arguments)
    result = answer.structuredContent or {
        "error": next(
            (part.text for part in answer.content if part.type == "text"), "CAD tool failed"
        )
    }
    if not answer.isError and name in PREVIEW_TOOLS:
        emit("option", option=result)
    return result
