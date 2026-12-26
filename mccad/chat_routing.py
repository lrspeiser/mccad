"""Route the user-facing answer, never raw tool payloads or reference text."""

import re
from typing import Literal

# Stable tool names and storage IDs. The Projects tree can use localized labels.
Destination = Literal[
    "testing",
    "purchasing",
    "assembly",
    "environment",
    "options",
    "simulation",
    "electrical",
    "parts",
    "make",
    "history",
]
TOPIC_IDS = {"testing": "checks", "simulation": "simulate"}

# Every tool in the union of the pinned chat profiles has a policy. These are
# hints for substantive explanations, not an instruction to move the tool's
# preview, export, decision controls or progress into another chat.
TOOL_GROUPS = {
    "testing": """
        assembly_check_fit assembly_verify cad_validate_exchange engineering_review inspect_design_goals
        joint_check release_preflight revision_recheck tolerance_evaluate
    """,
    "purchasing": "catalog_search catalog_part_get catalog_lock",
    "assembly": "assembly_review assembly_review_status assembly_solve assembly_tree assembly_revision save_make_guide",
    "environment": """
        propose_design_goals read_project_workflow search_project_pdf update_design_brief
        present_operating_context set_brief_checks robot_inputs
    """,
    "options": """
        decision_explain decision_reconsider design_optimize goal_layout joint_compare
        link_concept_preview robot_compare set_workflow_review
        study_define study_results study_submit
    """,
    "simulation": """
        analysis_case_plan analysis_result analysis_run four_bar_solve four_bar_travel
        motion_case_plan motion_run run_simulator preview_sweep simulation_export thermal_case_plan thermal_result thermal_run
    """,
    "electrical": """
        circuit_power_budget eda_design_read eda_export eda_import eda_plan eda_route
        eda_validate electromechanical_plan wire_assembly placement_wiring harness_assembly harness_plan harness_tree_solve
        mcad_ecad_check
    """,
    "parts": """
        bom_generate estimate_viewed_parts manufacturing_parts manufacturing_review
        mass_properties material_assign material_lookup model_tree read_make_parts
    """,
    "make": """
        cad_export cam_sequence cam_setup_plan cam_simulate drawing_generate drawing_inspect
        drawing_plan fabrication_packet manufacturing_export plan_manufacturing save_material_review
    """,
    "history": "review_history revision_read restore_project_brief restore_revision",
    # Native edits, handoffs, questions and interactive controls are inline.
    # The user or the agent can still request a separate topical explanation.
    "inline": """
        propose_equipment start_design_team design_team_results design_team_preview
        assembly_edit cad_import change_preview clarify_design design_schema drawing_preview
        feature_plan geometry_measure geometry_query image_to_cad image_trace iteration_preview
        job_cancel job_events job_retry job_status placement_inspect plate_preview
        write_project_chat read_project_discussions simulator_catalog project_sources
        post_design_update profile_compose project_configure remove_project_reference
        resolve_design_question robot_hybrid_preview share_design_finding show_interactive_view sketch_preview
        sketch_solve study_materialize suggest_subsystems swerve_draft
    """,
}
TOOL_TOPICS = {tool: topic for topic, names in TOOL_GROUPS.items() for tool in names.split()}

# The model can route by meaning in any language. These signals also cover a
# resumed model that answered in prose without calling the posting tool.
INTENT = {
    "testing": (
        r"test(?:ing)? (?:plan|protocol|checklist|procedure|steps)|pass[/ -]fail (?:criteria|checklist)|"
        r"how (?:do|can|would|should|could) (?:i|we|you) (?:best )?(?:test|verify|validate|check for)|"
        r"how to (?:test|verify|validate)|what (?:should (?:i|we) test|tests?)|ways? to test"
    ),
    "purchasing": (
        r"(?:shopping|purchasing|purchase|buy|procurement|sourcing|order) list|"
        r"(?:order|buy|source) (?:the |these |some )?(?:parts|hardware|components)|"
        r"(?:where|what|which|how) [^?!.]{0,55}?(?:buy|source|purchase|order|procure)|"
        r"what (?:parts|hardware|components|supplies) (?:will|do|would) (?:i|we) need|"
        r"(?:find|compare|recommend) (?:me |some )?(?:suppliers?|vendors?|quotes?)"
    ),
    "assembly": (
        r"assembl(?:y (?:guide|order|steps|sequence|instructions|checklist)|e (?:it|this|these|the|my))|"
        r"how (?:do|can|would|should|could) (?:i|we|you) (?:assemble|attach|fasten|join|connect)|"
        r"put [^?!.]{1,50}? together|go(?:es)? together|in what order [^?!.]{0,35}?assembl\w*"
    ),
    "simulation": r"simulat(?:e|ion|ing)|motion study|stress analysis|thermal analysis",
    "electrical": r"wir(?:ing|e (?:it|this|the))|pinout|electrical|circuit|schematic|power budget",
    "environment": (
        r"requirements|constraints|(?:operating|its|the) environment|environment (?:cad|model|chat)|"
        r"overlay (?:the |both )?(?:cad|models)|design brief|rank (?:the )?goals"
    ),
    "options": r"compare (?:the |these )?(?:options|designs|alternatives)|design options|trade[- ]?offs",
    "parts": r"bill of materials|bom|parts list|cost breakdown|material comparison|make or buy",
    "make": r"how (?:do|can|should) (?:i|we) (?:print|machine|fabricate)|manufacturing (?:plan|steps)|toolpaths?|print settings",
    "history": r"revision history|what (?:has )?changed|compare (?:the )?(?:versions|revisions)|change log",
}
NO_WORK = {
    "testing": r"no (?:physical )?tests? (?:needed|required)|nothing to test",
    "purchasing": (
        r"nothing (?:else )?to buy|no (?:extra |additional |purchased |bought )?"
        r"(?:purchases?|hardware|parts|components|fasteners)(?: (?:are )?(?:needed|required|to buy)|[.,!])|"
        r"(?:don.t|do not|won.t) need to (?:buy|order|purchase)"
    ),
    "assembly": r"no assembly|nothing to assemble|(?:one|single)[- ]piece|doesn.t need assembly",
}
INLINE = re.compile(
    r"\b(?:inline|here only|only here|in this chat|(?:no|without) (?:a |any )?(?:new |separate )?(?:threads?|chats?)|"
    r"(?:don.t|do not) (?:make|create|post|add|open|give|include) (?:a |any )?(?:new |separate )?(?:thread|chat|test|shopping|assembly|checklist)|"
    r"(?:skip|without|no) (?:a |the )?(?:test plan|shopping list|assembly steps|checklist)|"
    r"keep (?:it|this|everything) (?:here|together))\b",
    re.IGNORECASE,
)


def intents(ask: str) -> set[str]:
    return {
        name
        for name, pattern in INTENT.items()
        if re.search(rf"\b(?:{pattern})\b", ask, re.IGNORECASE)
    }


def routing_hint(ask: str) -> str:
    if INLINE.search(ask):
        return "Reply here only. Do not call post_design_update."
    candidates = sorted(intents(ask))
    if not candidates:
        return ""
    return (
        "Consider post_design_update for "
        + ", ".join(candidates)
        + ". Use it for actionable procedures, purchase details or substantial results. "
        "Skip empty topics and one-line answers. Never require a special phrase from the user."
    )


def destination(ask: str, answer: str, successful=()) -> str | None:
    """Use a clear user intent first. Generic answers require strong tool evidence."""
    if INLINE.search(ask) or not 60 <= len(answer) <= 16000:
        return None
    # Do not classify fenced code or quoted excerpts as an actionable procedure.
    body = re.sub(r"(?ms)^```.*?^```[^\n]*|^>[^\n]*", "", answer)
    lines = re.findall(r"(?m)^[ \t]*(?:[-*•]|\d+[.)]|\[ \]|[|#]+)[ \t]*(.{6,})$", body)
    items = sum(bool(re.search(r"\w", line)) for line in lines)
    heavy = items >= 3 or len(body) >= 650 or (items >= 2 and len(body) >= 220)
    topics = intents(ask)
    if len(topics) > 1:
        # Keep a mixed answer together unless the agent actually split it.
        return None
    if topics:
        target = next(iter(topics))
        if not heavy and not (
            target in {"testing", "assembly", "purchasing"} and (items >= 2 or len(body) >= 180)
        ):
            return None
    else:
        if not heavy:
            return None
        # Workspace reads and part lookups are often incidental to another task.
        candidates = {
            TOOL_TOPICS.get(name)
            for name in successful
            if name not in {"read_project_workflow", "revision_read", "manufacturing_parts"}
        }
        candidates.discard("inline")
        candidates.discard(None)
        if len(candidates) != 1:
            return None
        target = candidates.pop()
    if target in NO_WORK and re.search(NO_WORK[target], body, re.IGNORECASE):
        return None
    return target
