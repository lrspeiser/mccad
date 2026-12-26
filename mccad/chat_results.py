"""Presentation policy for scoped chat tools. Never execute or echo a tool payload."""

import re

from .chat_routing import TOOL_TOPICS, TOPIC_IDS

# Existing typed messages own these results. Don't add a second, generic card.
NATIVE = frozenset(
    [
        "save_make_guide",
        "update_design_brief",
        "set_workflow_review",
        "set_brief_checks",
        "restore_project_brief",
        "present_operating_context",
        "goal_layout",
        "decision_reconsider",
        "design_optimize",
        "propose_equipment",
        "design_team_preview",
        "change_preview",
        "clarify_design",
        "drawing_preview",
        "iteration_preview",
        "plate_preview",
        "post_design_update",
        "write_project_chat",
        "project_configure",
        "resolve_design_question",
        "share_design_finding",
        "show_interactive_view",
        "sketch_preview",
        "suggest_subsystems",
        "swerve_draft",
        "study_materialize",
        "catalog_lock",
        "electromechanical_plan",
        "material_assign",
        "restore_revision",
        "manufacturing_export",
        "plan_manufacturing",
        "save_material_review",
    ]
)

# Context reads, progress and controls aren't completed work. The actual result is
# emitted separately when available (including a completed job_status).
CONTEXT = frozenset(
    [
        "read_project_workflow",
        "revision_read",
        "manufacturing_parts",
        "read_project_discussions",
        "project_sources",
        "simulator_catalog",
        "search_project_pdf",
        "read_make_parts",
        "design_schema",
        "job_events",
        "placement_inspect",
        "start_design_team",
    ]
)

TITLES = dict(
    line.split(" ", 1)
    for line in """
run_simulator Simulation result
assembly_check_fit Assembly fit
assembly_verify Independent assembly check
cad_validate_exchange CAD exchange check
engineering_review Engineering review
inspect_design_goals Design goal check
joint_check Joint check
release_preflight Release checks
revision_recheck Revision checks
tolerance_evaluate Tolerance analysis
catalog_search Catalog matches
catalog_part_get Catalog part
assembly_review Assembly review
assembly_solve Assembly solution
assembly_review_status Assembly review
assembly_tree Assembly structure
assembly_revision Assembly revision
propose_design_goals Proposed goals
robot_inputs Design inputs
decision_explain Design decision
joint_compare Joint comparison
link_concept_preview Concept preview
robot_compare Design comparison
study_define Study definition
study_results Study results
study_submit Study submission
analysis_case_plan Analysis setup
analysis_result Analysis results
analysis_run Analysis run
four_bar_solve Linkage solution
four_bar_travel Linkage travel
motion_case_plan Motion setup
motion_run Motion results
preview_sweep Motion check
simulation_export Simulation export
thermal_case_plan Thermal setup
thermal_result Thermal results
thermal_run Thermal run
circuit_power_budget Power budget
eda_design_read Board design
eda_export Electronics export
eda_import Electronics import
eda_plan Board plan
eda_route Board routing
eda_validate Board checks
harness_assembly Harness assembly
harness_plan Harness plan
harness_tree_solve Harness routing
mcad_ecad_check Board fit
bom_generate Bill of materials
estimate_viewed_parts Part costs
manufacturing_review Manufacturing review
mass_properties Mass properties
material_lookup Material properties
model_tree Model structure
cad_export CAD export
cam_sequence Machining sequence
cam_setup_plan Machining setup
cam_simulate Machining simulation
drawing_generate Drawing
drawing_inspect Drawing inspection
drawing_plan Drawing plan
fabrication_packet Fabrication packet
review_history Design history
design_team_results Component design
wire_assembly Electrical layout
placement_wiring STEP wiring study
assembly_edit Assembly changes
cad_import Imported CAD
feature_plan Feature plan
geometry_measure Measurements
geometry_query Geometry
image_to_cad CAD from image
image_trace Image outline
job_cancel Study cancellation
job_retry Study retry
job_status Completed study
profile_compose Profile
remove_project_reference Reference removed
robot_hybrid_preview Combined preview
sketch_solve Sketch solution
""".strip().splitlines()
)

# Never put attached content, local paths, opaque handles, scripts or binary
# geometry into the transcript. Values render as selectable plain text.
_PRIVATE = re.compile(
    r"(?:^|_)(?:token|secret|cookie|password|key|authorization|auth|session|url|uri|path|"
    r"handle|directory|project|branch|run|revision|html|svg|base64|image|bytes|data|blob|"
    r"script|code|command|stdout|stderr|prompt|source_text|graph|mesh|vertices|triangles|"
    r"points|attachment|raw|payload|content|instructions|traceback)(?:_|$)",
    re.IGNORECASE,
)
_HIDDEN = re.compile(
    r"(?:^|\s)~?/[\w.]|[A-Za-z]:\\|://|(?:token|secret|password|api.key)\s*[:=]|"
    r"Bearer\s|<\s*(?:html|script|svg|iframe)|[A-Za-z0-9+/=_-]{65,}",
    re.IGNORECASE,
)
_PRIORITY = (
    "status",
    "outcome",
    "passed",
    "summary",
    "title",
    "description",
    "result",
    "value",
    "measurement",
    "mass_kg",
    "volume_mm3",
    "warnings",
    "issues",
    "error",
    "distance_mm",
    "mass_g",
    "total",
)


def _fields(value):
    rows = []
    limited = False

    def visit(obj, path, depth):
        nonlocal limited
        if obj is None:
            return
        if len(rows) >= 100 or depth > 7:
            limited = True
            return
        if isinstance(obj, dict):
            keys = list(obj)
            for key in sorted(
                keys, key=lambda k: _PRIORITY.index(k) if k in _PRIORITY else len(_PRIORITY)
            ):
                if len(rows) >= 100:
                    limited = True
                    break
                if (
                    not isinstance(key, str)
                    or len(key) > 70
                    or _PRIVATE.search(key)
                    or _HIDDEN.search(key)
                ):
                    continue
                label = key.replace("_", " ").strip()
                visit(obj[key], path + [label[:1].upper() + label[1:]], depth + 1)
            return
        if isinstance(obj, list):
            if len(obj) <= 8 and all(type(x) in (int, float) for x in obj):
                text = ", ".join(map(str, obj)) or "None"
            else:
                if len(obj) > 100:
                    limited = True
                for i, entry in enumerate(obj[:100], 1):
                    visit(entry, path + [str(i)], depth + 1)
                return
        elif isinstance(obj, bool):
            text = "Yes" if obj else "No"
        elif isinstance(obj, (int, float, str)):
            text = str(obj).strip()
            if not text or _HIDDEN.search(text):
                return
        else:
            return
        if len(text) > 480:
            limited = True
            text = text[:479] + "…"
        rows.append({"label": " · ".join(path)[-140:] or "Result", "value": text})

    visit(value, [], 0)
    return rows, limited


def _estimate(value):
    """Preserve price basis and gaps, and show one row per part instead of internal keys."""

    def price(cents, currency="USD"):
        if not isinstance(cents, int) or not currency:
            return "Unpriced"
        return f"{currency} {cents / 100:,.2f}"

    items = value["items"]
    costs = value.get("subtotal_minor") or {}
    subtotal = " + ".join(price(v, k) for k, v in costs.items())
    lines = [
        f"{len(items)} part lines",
        f"{value.get('unassigned_lines', 0)} unassigned",
        f"{value.get('unpriced_purchase_lines', 0)} unpriced purchases",
    ]
    if subtotal:
        lines.insert(0, subtotal + " priced subtotal")
    detail = {"summary": " · ".join(lines)}
    scenarios = value.get("scenarios") or {}
    for total in scenarios.get("totals", []):
        detail[f"Build {total['volume']:,}"] = (
            price(total["batch"]) + f" batch · {total['missing']} unpriced"
        )
    if value.get("scope"):
        detail["scope"] = value["scope"]
    for idx, item in enumerate(items, 1):
        name = item.get("item") or "Part"
        detail[f"{idx} · {name} × {item.get('quantity', 1)}"] = " · ".join(
            str(v)
            for v in (
                item.get("method"),
                item.get("vendor"),
                item.get("sku"),
                price(item.get("total_minor"), item.get("currency")),
                item.get("note"),
            )
            if v
        )
    if scenarios:
        detail["assumptions"] = scenarios.get("assumptions")
        for idx, part in enumerate(scenarios.get("parts", []), 1):
            for route in part.get("routes", []):
                lots = [
                    f"{lot['volume']:,} × {price(lot['batch'])} batch"
                    for lot in route.get("lots", [])
                ]
                detail[f"{idx} · {part['name']} · {route['title']}"] = " · ".join(
                    [*lots, route["change"]]
                )
    return detail


def _goal_summary(item):
    """Distinguish a measured contact from a general wall or path warning."""
    if not item.get("access") and isinstance(item.get("assembly_check"), dict):
        return item["assembly_check"].get("headline")
    access = item.get("access")
    if not isinstance(access, dict) or access.get("status") not in ("blocked", "clear"):
        return None
    data = access.get("input")
    summary = "Probe touched part" if access["status"] == "blocked" else "Probe path clear"
    if isinstance(data, dict):
        origin = data.get("start_mm")
        if isinstance(origin, list) and len(origin) == 3 and all(type(x) in (int, float) for x in origin):
            summary += " from (" + ", ".join(f"{x:g}" for x in origin) + ") mm"
        length = data.get("length_mm")
        if type(length) in (int, float):
            summary += f" · {length:g} mm travel"
    if item.get("flags"):
        summary += " · Review flags"
    return summary


def receipts(tool, value, *, destination=None, title=None):
    if (tool not in TITLES and not title) or not isinstance(value, dict):
        return
    # Reading a connected STEP leaves the active design unchanged. Keep the
    # progress events and the assistant's answer, without suggesting that a
    # transient import or a page of faces can be opened on the design canvas.
    if tool == "cad_import" and value.get("connected_review"):
        return
    if tool in ("geometry_query", "geometry_measure"):
        source = value.get("source")
        if isinstance(source, dict) and source.get("kind") == "exchange":
            return
    if tool == "run_simulator" and value.get("evidence"):
        from .assembly_simulation import receipt
        yield receipt(value)
        return
    if tool in ("wire_assembly","placement_wiring") and "counts" in value:
        from .electrical import receipt
        yield receipt(tool,value)
        return
    # Empty supplier lookups are intermediate research, not an order list.
    if tool == "catalog_search" and value.get("offers") == []:
        return
    if tool == "job_status" and value.get("state") != "complete":
        return
    topic = destination or TOOL_TOPICS[tool]
    topic = TOPIC_IDS.get(topic, topic)
    if tool == "design_team_results":
        outputs = value.get("components", {})
        if not isinstance(outputs, dict):
            return
    else:
        outputs = {None: value}
    for component, item in outputs.items():
        if component is not None and (not isinstance(component, str) or _HIDDEN.search(component)):
            continue
        title = title or TITLES[tool]
        if tool == "estimate_viewed_parts" and isinstance(item.get("items"), list):
            try:
                item = _estimate(item)
            except (AttributeError, KeyError, ValueError, TypeError):
                # Keep a readable result even if the engine and app versions differ.
                pass
        fields, limited = _fields(item)
        if component:
            title = component[:80]
        if not fields:
            continue
        lead = fields[0]
        if tool == "feature_plan" and item.get("status") == "invalid":
            reasons = [
                r["value"]
                for r in fields
                if r["label"].startswith("Issues · ") or r["label"] == "Diagnostic"
            ]
            if reasons:
                lead = {"label": "Repair before building", "value": " · ".join(reasons[:3])}
        summary = (
            lead["value"] if lead["label"] == "Summary" else lead["label"] + " · " + lead["value"]
        )
        if tool in ("inspect_design_goals", "assembly_verify"):
            summary = _goal_summary(item) or summary
        yield {
            "tool": tool,
            "title": title,
            "topic": topic,
            "component": bool(component),
            "summary": summary[:180],
            "fields": fields,
            "limited": limited,
        }
