"""Shared route and tool policy for the private HTTP service and MCP client."""

from .team import CURRENT, TeamEmpty, active

SESSION = "/v2/team/session"
REDEEM = "/v2/team/invitations/redeem"
READ = {
    "eda_design_read": "/v2/eda/read",
    "profile_compose": "/v2/sketch/profile",
    "four_bar_travel": "/v2/assembly/four-bar/travel",
    "four_bar_solve": "/v2/assembly/four-bar",
    "harness_tree_solve": "/v2/electrical/harness-tree",
    "team_session": SESSION,
    "project_members": "/v2/team/members",
    "review_comment": "/v2/team/review",
    "project_open": "/v2/projects/open",
    "workspace_capabilities": "/v2/workspace/capabilities",
    "requirements_read": "/v2/requirements/read",
    "project_bundle": "/v2/projects/bundle",
    "revision_read": "/v2/read",
    "revision_list": "/v2/revisions/list",
    "revision_diff": "/v2/revisions/diff",
    "revision_branch_list": "/v2/revisions/branches",
    "model_tree": "/v2/model/tree",
    "geometry_query": "/v2/geometry/query",
    "geometry_measure": "/v2/geometry/measure",
    "review_history": "/v2/review/history",
    "issue_list": "/v2/review/issues",
    "tolerance_evaluate": "/v2/analysis/tolerance",
    "thermal_result": "/v2/analysis/thermal/result",
    "reference_resolve": "/v2/geometry/resolve",
    "assembly_tree": "/v2/assembly/tree",
    "artifact_manifest": "/v2/artifacts/manifest",
    "artifact_read": "/v2/artifact",
    "evidence_read": "/v2/evidence/read",
    "study_results": "/v2/studies/results",
    "job_status": "/v2/jobs/status",
    "job_events": "/v2/jobs/events",
}
EDIT = {
    "robot_subsystems": "/v2/robots/subsystems",
    "robot_field": "/v2/robots/field",
    "robot_mount_check": "/v2/robots/mount",
    "robot_articulate": "/v2/robots/articulate",
    "robot_motion_pose": "/v2/robots/motion/pose",
    "robot_motion_compare": "/v2/robots/motion/compare",
    "guide_observe": "/v2/guide/observe",
    "guide_study": "/v2/guide/study",
    "video_rig": "/v2/video/rig",
    "video_signals": "/v2/video/signals",
    "video_inspect": "/v2/video/inspect",
    "video_track": "/v2/video/track",
    "video_replay": "/v2/video/replay",
    "robot_video_review": "/v2/robots/video/review",
    "robot_hybrid_study": "/v2/robots/fleet",
    "robot_hybrid_export": "/v2/robots/export",
    "robot_inputs": "/v2/robots/inputs",
    "robot_hybrid_preview": "/v2/robots/hybrid",
    "robot_compare": "/v2/robots/compare",
    "image_trace": "/v2/picture/trace",
    "image_to_cad": "/v2/picture/preview",
    "joint_compare": "/v2/analysis/joint/compare",
    "joint_check": "/v2/analysis/joint",
    "eda_route": "/v2/eda/route",
    "eda_import": "/v2/eda/import",
    "eda_plan": "/v2/eda/plan",
    "eda_validate": "/v2/eda/validate",
    "eda_export": "/v2/eda/export",
    "harness_assembly": "/v2/electrical/harness-assembly",
    "revision_recheck": "/v2/revisions/recheck",
    "project_create": "/v2/projects/create",
    "project_configure": "/v2/projects/configure",
    "requirements_update": "/v2/requirements/update",
    "change_preview": "/v2/changes/preview",
    "change_commit": "/v2/changes/commit",
    "revision_branch": "/v2/revisions/branch",
    "revision_merge_preview": "/v2/revisions/merge/preview",
    "revision_restore": "/v2/revisions/restore",
    "revision_build": "/v2/build",
    "feature_plan": "/v2/features/plan",
    "artifact_register": "/v2/artifacts/register",
    "project_import": "/v2/projects/import",
    "cad_import": "/v2/cad/import",
    "cad_export": "/v2/cad/export",
    "cad_heal": "/v2/cad/heal",
    "cad_validate_exchange": "/v2/cad/validate",
    "assembly_edit": "/v2/assembly/edit",
    "drawing_plan": "/v2/drawings/plan",
    "drawing_generate": "/v2/drawings/generate",
    "bom_generate": "/v2/bom/generate",
    "catalog_search": "/v2/catalog/search",
    "catalog_part_get": "/v2/catalog/part",
    "material_lookup": "/v2/materials/lookup",
    "material_assign": "/v2/materials/assign",
    "mass_properties": "/v2/analysis/mass",
    "thermal_case_plan": "/v2/analysis/thermal/plan",
    "thermal_run": "/v2/analysis/thermal/run",
    "fabrication_packet": "/v2/release/packet",
    "cam_sequence": "/v2/cam/sequence",
    "cam_setup_plan": "/v2/cam/setup",
    "cam_simulate": "/v2/cam/simulate",
    "evidence_add": "/v2/evidence/add",
    "study_define": "/v2/studies/define",
    "study_submit": "/v2/studies/submit",
    "study_materialize": "/v2/studies/materialize",
    "job_cancel": "/v2/jobs/cancel",
    "job_retry": "/v2/jobs/retry",
}
PREFLIGHT = {"release_preflight": "/v2/release/preflight"}
APPROVE = {
    "cam_post": "/v2/cam/post",
    "release_authorize": "/v2/release/authorize",
    "release_publish": "/v2/release/publish",
}
ADMIN = {
    "project_access_update": "/v2/team/access",
    "audit_list": "/v2/team/audit",
}
TOOLS = {
    "viewer": READ,
    "editor": READ | EDIT | PREFLIGHT,
    "approver": READ | PREFLIGHT | APPROVE,
    "admin": READ | EDIT | PREFLIGHT | ADMIN,
}


def session(_request: TeamEmpty):
    actor = active(CURRENT.get())
    return {"project": actor.project, "member": actor.member, "role": actor.role}


def can_call(actor, route):
    return route in TOOLS[actor.role].values()
