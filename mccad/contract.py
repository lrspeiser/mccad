"""Generate the local HTTP service contract. Use python -m mccad.contract."""

import json

from pydantic.json_schema import models_json_schema

from .cad_ingest import UploadSource
from .http import COMMANDS
from .revisions import ROOT, Replace


def definition():
    # Let Pydantic resolve names across all routes together. A team comment
    # Anchor, for example, cannot overwrite the point constraint of a sketch.
    types = dict.fromkeys([Replace, *[cls for cls, _ in COMMANDS.values()]])
    refs, shared = models_json_schema(
        [(cls, "validation") for cls in types], ref_template="#/components/schemas/{model}"
    )
    schemas = shared["$defs"]
    obj = {"type": "object"}
    schemas["OperationResult"] = obj
    schemas["AssemblyResult"] = {
        "type": "object",
        "required": ["handle", "status", "summary", "items", "matches", "sha256"],
        "properties": {
            "handle": {"type": "string"},
            "summary": obj,
            "status": {"const": "review_only"},
            "items": {"type": "array", "items": obj},
            "matches": {"type": "integer"},
            "sha256": obj,
            "groups": {"type": "array", "items": obj},
            "group_count": {"type": "integer"},
        },
    }
    schemas["AssemblyEditResult"] = {
        **obj,
        "required": ["source", "status", "summary", "items"],
        "properties": {
            "source": {"type": "string"},
            "status": {"enum": ["preview", "review_only"]},
            "summary": obj,
            "items": {"type": "array", "items": obj},
            "handle": {"type": "string"},
        },
    }
    sha = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
    run = {"type": "string", "pattern": "^[a-f0-9]{32}$"}
    schemas["ScreenResult"] = {
        "type": "object",
        "required": ["summary", "front", "truncated"],
        "properties": {
            "summary": {
                **obj,
                "required": ["selected", "evaluated", "feasible", "front_count"],
                "properties": {
                    "selected": {"type": ["object", "null"]},
                    **{k: {"type": "integer"} for k in ("evaluated", "feasible", "front_count")},
                },
            },
            "front": {"type": "array", "maxItems": 25, "items": obj},
            "truncated": {"type": "boolean"},
        },
    }
    schemas["Manifest"] = {
        "type": "object",
        "required": ["status", "run", "candidate_id", "study_sha256", "sha256", "fea", "spice"],
        "properties": {
            "run": run,
            "candidate_id": {"type": "string"},
            "study_sha256": sha,
            "status": {"const": "exploratory"},
            "sha256": {**obj, "additionalProperties": sha},
            "fea": {"type": ["object", "null"]},
            "spice": {"type": ["object", "null"]},
        },
    }

    graph = json.loads(
        (ROOT / "contracts/model.json")
        .read_text()
        .replace("#/$defs/", "#/components/schemas/Model__")
    )
    graph.pop("$schema")
    schemas.update({"Model__" + name: item for name, item in graph.pop("$defs").items()})
    schemas["Model"] = graph
    schemas["Custom"]["properties"]["graph"] = {"$ref": "#/components/schemas/Model"}
    replace_name = refs[Replace, "validation"]["$ref"].rsplit("/", 1)[1]
    schemas[replace_name]["properties"]["value"] = {"$ref": "#/components/schemas/Model__Feature"}
    schemas["Revision"] = {
        **obj,
        "required": ["project", "revision", "source", "parent", "changed"],
        "properties": {
            "project": {"type": "string"},
            "revision": sha,
            "source": obj,
            "parent": {"type": ["string", "null"]},
            "changed": {"type": "array", "items": {"type": "string"}},
        },
    }
    schemas["SweepResult"] = {
        **obj,
        "required": ["revision", "evaluated", "feasible", "front", "selected"],
    }
    schemas["Package"] = {
        **obj,
        "required": ["revision", "handle", "run", "status", "sha256", "warnings"],
        "properties": {
            "revision": sha,
            "handle": {"type": "string"},
            "run": run,
            "status": {"enum": ["exploratory", "empty"]},
            "geometry": {"const": "empty"},
            "sha256": {**obj, "additionalProperties": sha},
            "warnings": {"type": "array", "items": {"type": "string"}},
        },
    }
    schemas["Package"]["properties"].update(
        motion=obj, stress=obj, joints=obj, splice=obj, service=obj
    )
    schemas["NativeMotionPackage"] = {
        "allOf": [
            {"$ref": "#/components/schemas/Package"},
            {
                **obj,
                "required": ["native_motion"],
                "properties": {
                    "native_motion": {
                        **obj,
                        "required": [
                            "status",
                            "query_count",
                            "pair_count",
                            "witness",
                            "tightest_sample",
                            "certified_lower_gap_mm",
                        ],
                        "properties": {
                            "status": {"enum": ["clear", "blocked", "unresolved"]},
                            "query_count": {"type": "integer"},
                            "pair_count": {"type": "integer"},
                            "witness": {"type": ["object", "null"]},
                            "tightest_sample": obj,
                            "certified_lower_gap_mm": {"type": ["number", "null"]},
                        },
                    }
                },
            },
        ]
    }
    schemas["ChangePreview"] = {
        **obj,
        "required": ["handle", "revision", "status", "can_commit", "issues", "sha256"],
        "properties": {
            **schemas["Package"]["properties"],
            "status": {"const": "preview"},
            "can_commit": {"type": "boolean"},
            "issues": {"type": "array", "items": obj},
        },
    }
    schemas["MotionPackage"] = {
        "allOf": [
            {"$ref": "#/components/schemas/Package"},
            {
                **obj,
                "required": ["motion"],
                "properties": {
                    "motion": {
                        **obj,
                        "required": ["status", "moving", "witness", "query_count", "dynamics"],
                        "properties": {
                            "status": {"enum": ["clear", "blocked", "unresolved"]},
                            "moving": {"type": "array", "items": {"type": "string"}},
                            "witness": {"type": ["object", "null"]},
                            "query_count": {"type": "integer"},
                            "dynamics": obj,
                        },
                    }
                },
            },
        ]
    }
    schemas["InspectionReport"] = {
        **obj,
        "required": [
            "status",
            "missing",
            "results",
            "basis",
            "sample",
            "assembly_sha256",
            "plan_sha256",
            "hardware_qualified",
        ],
        "properties": {
            "status": {"enum": ["outside_limits", "uncertain", "incomplete", "within_limits"]},
            "missing": {"type": "array", "items": {"type": "string"}},
            "results": {"type": "array", "items": obj},
            "basis": {"enum": ["simulated", "physical"]},
            "sample": {"type": "string"},
            "assembly_sha256": sha,
            "plan_sha256": sha,
            "hardware_qualified": {"const": False},
        },
    }
    schemas["Decision"] = {
        **obj,
        "required": [
            "outcome",
            "brief_sha256",
            "kind",
            "screen",
            "attempts",
            "limitations",
            "selected",
            "bundle",
        ],
        "properties": {
            "outcome": {
                "enum": [
                    "selected",
                    "screen_only",
                    "no_screen_match",
                    "budget_exhausted",
                    "all_trials_rejected",
                ]
            },
            "brief_sha256": sha,
            "kind": {"type": "string"},
            "screen": obj,
            "attempts": {"type": "array", "items": obj, "maxItems": 12},
            "limitations": {"type": "array", "items": {"type": "string"}},
            "selected": {"type": ["string", "null"]},
            "bundle": {"oneOf": [{"$ref": "#/components/schemas/Package"}, {"type": "null"}]},
        },
    }
    schemas["Chunk"] = {
        **obj,
        "required": ["offset", "size", "base64", "next_offset", "sha256"],
        "properties": {
            "offset": {"type": "integer"},
            "size": {"type": "integer"},
            "base64": {"type": "string", "contentEncoding": "base64"},
            "next_offset": {"type": ["integer", "null"]},
            "sha256": sha,
        },
    }

    def media(schema):
        return {"application/json": {"schema": schema}}

    def responses(content):
        return {
            "200": {"description": "Success", "content": content},
            "401": {"description": "Invalid or missing token"},
        }

    paths = {
        "/v1/catalog": {"get": {"operationId": "catalogList", "responses": responses(media(obj))}}
    }
    paths["/v2/catalog"] = {
        "get": {"operationId": "equipmentCatalog", "responses": responses(media(obj))}
    }
    paths["/v2/model"] = {
        "get": {"operationId": "designSchema", "responses": responses(media(obj))}
    }
    paths["/v1/artifacts/{run}/{name}"] = {
        "get": {
            "operationId": "artifactRead",
            "parameters": [
                {"in": "path", "required": True, "name": "run", "schema": run},
                {"in": "path", "required": True, "name": "name", "schema": {"type": "string"}},
            ],
            "responses": {
                **responses({"*/*": {"schema": {"type": "string", "format": "binary"}}}),
                "404": {"description": "Unknown run or artifact"},
            },
        }
    }
    paths["/v2/uploads/{format}/{sha256}"] = {
        "put": {
            "operationId": "uploadCad",
            "parameters": [
                {
                    "in": "path",
                    "name": "format",
                    "required": True,
                    "schema": UploadSource.model_json_schema()["properties"]["format"],
                },
                {"in": "path", "name": "sha256", "required": True, "schema": sha},
                {
                    "in": "header",
                    "name": "Content-Length",
                    "required": True,
                    "schema": {"type": "integer", "minimum": 1},
                },
            ],
            "requestBody": {
                "required": True,
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                },
            },
            "responses": {
                **responses(media(obj)),
                "400": {"description": "Upload interrupted"},
                "409": {"description": "Upload digest mismatch"},
                "411": {"description": "Content-Length required"},
                "413": {"description": "Upload exceeds configured size limit"},
                "422": {"description": "Invalid format, digest or size"},
            },
        }
    }
    for name, op, res in (
        ("/v2/agent/start", "agentSessionStart", "OperationResult"),
        ("/v2/agent/tool", "agentSessionTool", "OperationResult"),
        ("/v2/assembly/four-bar", "fourBarSolve", "OperationResult"),
        ("/v2/electrical/harness-tree", "harnessTreeSolve", "OperationResult"),
        ("/v2/electrical/harness-assembly", "harnessAssembly", "OperationResult"),
        ("/v2/agent/handoff", "agentSessionHandoff", "OperationResult"),
        ("/v2/assembly/four-bar/travel", "fourBarTravel", "OperationResult"),
        ("/v2/sketch/profile", "profileCompose", "OperationResult"),
        ("/v2/review/history", "reviewHistory", "OperationResult"),
        ("/v2/drawing/inspect", "drawingInspect", "OperationResult"),
        ("/v2/drawing/preview", "drawingPreview", "OperationResult"),
        ("/v2/drawing/step", "drawingStep", "OperationResult"),
        ("/v2/sketch/submit", "sketchSubmit", "OperationResult"),
        ("/v2/sketch/chat", "sketchChat", "OperationResult"),
        ("/v2/sketch/read", "sketchRead", "OperationResult"),
        ("/v2/picture/trace", "imageTrace", "OperationResult"),
        ("/v2/picture/preview", "imageToCad", "OperationResult"),
        ("/v2/goals/goal-define", "goalDefine", "OperationResult"),
        ("/v2/goals/goal-decompose", "goalDecompose", "OperationResult"),
        ("/v2/goals/system-model", "systemModel", "OperationResult"),
        ("/v2/goals/architecture-generate", "architectureGenerate", "OperationResult"),
        ("/v2/goals/architecture-combine", "architectureCombine", "OperationResult"),
        ("/v2/goals/flow-analyze", "flowAnalyze", "OperationResult"),
        ("/v2/goals/bottleneck-find", "bottleneckFind", "OperationResult"),
        ("/v2/goals/sensitivity-analyze", "sensitivityAnalyze", "OperationResult"),
        ("/v2/goals/experiment-plan", "experimentPlan", "OperationResult"),
        ("/v2/goals/design-optimize", "designOptimize", "OperationResult"),
        ("/v2/goals/decision-explain", "decisionExplain", "OperationResult"),
        ("/v2/goals/decision-reconsider", "decisionReconsider", "OperationResult"),
        ("/v2/goals/goal-video", "goalVideo", "OperationResult"),
        ("/v2/goals/goal-layout", "goalLayout", "OperationResult"),
        ("/v2/mechanisms/recognize", "mechanismRecognize", "OperationResult"),
        ("/v2/mechanisms/review", "mechanismReview", "OperationResult"),
        ("/v2/mechanisms/video", "mechanismVideo", "OperationResult"),
        ("/v2/robots/subsystems", "robotSubsystems", "OperationResult"),
        ("/v2/robots/field", "robotField", "OperationResult"),
        ("/v2/robots/mount", "robotMountCheck", "OperationResult"),
        ("/v2/robots/articulate", "robotArticulate", "OperationResult"),
        ("/v2/robots/motion/pose", "robotMotionPose", "OperationResult"),
        ("/v2/robots/motion/compare", "robotMotionCompare", "OperationResult"),
        ("/v2/roller/survey", "rollerSurvey", "OperationResult"),
        ("/v2/roller/replay", "rollerReplay", "OperationResult"),
        ("/v2/roller/recovery", "rollerRecovery", "OperationResult"),
        ("/v2/roller/redesign", "rollerRedesign", "OperationResult"),
        ("/v2/roller/compare", "rollerCompare", "OperationResult"),
        ("/v2/material/identify", "materialIdentify", "OperationResult"),
        ("/v2/transfer/3d", "transfer3D", "OperationResult"),
        ("/v2/stereo/reconstruct", "stereoReconstruct", "OperationResult"),
        ("/v2/transfer/redesign", "transferRedesign", "OperationResult"),
        ("/v2/drive/redesign", "driveRedesign", "OperationResult"),
        ("/v2/guide/observe", "guideObserve", "OperationResult"),
        ("/v2/guide/study", "guideStudy", "OperationResult"),
        ("/v2/video/rig", "videoRig", "OperationResult"),
        ("/v2/video/signals", "videoSignals", "OperationResult"),
        ("/v2/video/inspect", "videoInspect", "OperationResult"),
        ("/v2/video/track", "videoTrack", "OperationResult"),
        ("/v2/video/replay", "videoReplay", "OperationResult"),
        ("/v2/robots/video/review", "robotVideoReview", "OperationResult"),
        ("/v2/robots/kitbot", "kitbotTrial", "OperationResult"),
        ("/v2/robots/fleet", "robotHybridStudy", "OperationResult"),
        ("/v2/robots/export", "robotHybridExport", "OperationResult"),
        ("/v2/robots/compare", "robotCompare", "OperationResult"),
        ("/v2/robots/inputs", "robotInputs", "OperationResult"),
        ("/v2/robots/hybrid", "robotHybridPreview", "OperationResult"),
        ("/v2/revisions/recheck", "revisionRecheck", "OperationResult"),
        ("/v2/eda/route", "edaRoute", "OperationResult"),
        ("/v2/analysis/joint/compare", "jointCompare", "OperationResult"),
        ("/v1/screen", "studyScreen", "ScreenResult"),
        ("/v1/build", "candidateBuild", "Manifest"),
        ("/v2/synthesize", "designSynthesize", "Decision"),
        ("/v2/inspect", "designInspect", "InspectionReport"),
        ("/v2/assembly", "assemblyReview", "AssemblyResult"),
        ("/v2/catalog/search", "catalogSearch", "OperationResult"),
        ("/v2/catalog/part", "catalogPartGet", "OperationResult"),
        ("/v2/catalog/offer", "catalogOffer", "OperationResult"),
        ("/v2/catalog/lock", "catalogLock", "ChangePreview"),
        ("/v2/bom/generate", "bomGenerate", "OperationResult"),
        ("/v2/bom/compare", "bomCompare", "OperationResult"),
        ("/v2/bom/order-list", "orderListExport", "OperationResult"),
        ("/v2/artifacts/manifest", "artifactManifest", "OperationResult"),
        ("/v2/release/packet", "fabricationPacket", "OperationResult"),
        ("/v2/release/preflight", "releasePreflight", "OperationResult"),
        ("/v2/release/authorize", "releaseAuthorize", "OperationResult"),
        ("/v2/release/publish", "releasePublish", "OperationResult"),
        ("/v2/artifacts/register", "artifactRegister", "OperationResult"),
        ("/v2/eda/harness", "harnessPlan", "OperationResult"),
        ("/v2/analysis/simulation-export", "simulationExport", "OperationResult"),
        ("/v2/eda/change/plan", "electromechanicalPlan", "OperationResult"),
        ("/v2/eda/change/commit", "electromechanicalCommit", "OperationResult"),
        ("/v2/eda/import", "edaImport", "OperationResult"),
        ("/v2/eda/read", "edaDesignRead", "OperationResult"),
        ("/v2/eda/plan", "edaPlan", "OperationResult"),
        ("/v2/eda/validate", "edaValidate", "OperationResult"),
        ("/v2/eda/fit", "mcadEcadCheck", "OperationResult"),
        ("/v2/eda/export", "edaExport", "OperationResult"),
        ("/v2/cad/import", "cadImport", "AssemblyResult"),
        ("/v2/cad/export", "cadExport", "OperationResult"),
        ("/v2/cad/heal", "cadHeal", "OperationResult"),
        ("/v2/cam/sequence", "camSequence", "OperationResult"),
        ("/v2/cam/setup", "camSetupPlan", "OperationResult"),
        ("/v2/cam/simulate", "camSimulate", "OperationResult"),
        ("/v2/cam/post", "camPost", "OperationResult"),
        ("/v2/evidence/add", "evidenceAdd", "OperationResult"),
        ("/v2/evidence/read", "evidenceRead", "OperationResult"),
        ("/v2/cad/validate", "cadValidateExchange", "OperationResult"),
        ("/v2/assembly/edit", "assemblyEdit", "AssemblyEditResult"),
        ("/v2/assembly/revision", "assemblyRevision", "AssemblyEditResult"),
        ("/v2/assembly/match", "assemblyMatch", "OperationResult"),
        ("/v2/assembly/layout", "assemblyLayout", "OperationResult"),
        ("/v2/assembly/tree", "assemblyTree", "OperationResult"),
        ("/v2/assembly/mates/solve", "assemblySolve", "OperationResult"),
        ("/v2/assembly/mates/preview", "assemblyMatePlan", "ChangePreview"),
        ("/v2/assembly/fit", "assemblyCheckFit", "Package"),
        ("/v2/motion/plan", "motionCasePlan", "OperationResult"),
        ("/v2/motion/run", "motionRun", "NativeMotionPackage"),
        ("/v2/drawings/plan", "drawingPlan", "OperationResult"),
        ("/v2/drawings/generate", "drawingGenerate", "OperationResult"),
        ("/v2/analysis/joint", "jointCheck", "OperationResult"),
        ("/v2/materials/lookup", "materialLookup", "OperationResult"),
        ("/v2/materials/assign", "materialAssign", "OperationResult"),
        ("/v2/analysis/mass", "massProperties", "OperationResult"),
        ("/v2/analysis/plan", "analysisCasePlan", "OperationResult"),
        ("/v2/analysis/run", "analysisRun", "OperationResult"),
        ("/v2/analysis/result", "analysisResult", "OperationResult"),
        ("/v2/analysis/thermal/plan", "thermalCasePlan", "OperationResult"),
        ("/v2/analysis/thermal/run", "thermalRun", "OperationResult"),
        ("/v2/analysis/thermal/result", "thermalResult", "OperationResult"),
        ("/v2/assembly/sweep", "assemblySweep", "OperationResult"),
        ("/v2/assembly/jobs/start", "assemblyJobStart", "OperationResult"),
        ("/v2/assembly/jobs/status", "assemblyJobStatus", "OperationResult"),
        ("/v2/assembly/jobs/cancel", "assemblyJobCancel", "OperationResult"),
        ("/v2/qualification", "qualificationGate", "OperationResult"),
        ("/v2/qualification/replay", "qualificationReplay", "OperationResult"),
        ("/v2/motion", "designMotion", "MotionPackage"),
        ("/v2/revisions", "revisionWrite", "Revision"),
        ("/v2/workflow/read", "workflowRead", "OperationResult"),
        ("/v2/workflow/notes", "workflowSaveNotes", "OperationResult"),
        ("/v2/workflow/attachments", "workflowAttach", "OperationResult"),
        ("/v2/workflow/pdf/search", "workflowPdfSearch", "OperationResult"),
        ("/v2/workflow/attachments/read", "workflowAttachmentRead", "OperationResult"),
        ("/v2/workflow/attachments/remove", "workflowAttachmentRemove", "OperationResult"),
        ("/v2/workflow/analyze", "workflowAnalyze", "OperationResult"),
        ("/v2/workflow/review", "workflowSaveReview", "OperationResult"),
        ("/v2/workflow/activity", "workflowActivityAppend", "OperationResult"),
        ("/v2/make", "makeAction", "OperationResult"),
        ("/v2/placements/action", "placementAction", "OperationResult"),
        ("/v2/workflow/focus", "workflowFocus", "OperationResult"),
        ("/v2/workflow/decision", "workflowDecision", "OperationResult"),
        ("/v2/engineering/review", "engineeringReview", "OperationResult"),
        ("/v2/electrical/power", "circuitPowerBudget", "OperationResult"),
        ("/v2/parts/estimate", "projectPartsEstimate", "OperationResult"),
        ("/v2/workflow/evidence", "workflowLinkEvidence", "OperationResult"),
        ("/v2/design/checkpoints/preview", "designIterationPreview", "ChangePreview"),
        ("/v2/design/review/preview", "designReviewPreview", "ChangePreview"),
        ("/v2/design/preview/read", "designPreviewRead", "OperationResult"),
        ("/v2/projects/timeline", "projectTimeline", "OperationResult"),
        ("/v2/projects/chat/list", "projectChatList", "OperationResult"),
        ("/v2/projects/chat/read", "projectChatRead", "OperationResult"),
        ("/v2/viewer/open", "viewerOpen", "OperationResult"),
        ("/v2/viewer/context", "viewerContext", "OperationResult"),
        ("/v2/projects/grotto", "grottoProject", "OperationResult"),
        ("/v2/projects/share", "projectShare", "OperationResult"),
        ("/v2/viewer/libraries", "viewerLibraries", "OperationResult"),
        ("/v2/viewer/files", "viewerFiles", "OperationResult"),
        ("/v2/viewer/highlight", "viewerHighlight", "OperationResult"),
        ("/v2/viewer/compare", "viewerCompare", "OperationResult"),
        ("/v2/viewer/style", "viewerSetView", "OperationResult"),
        ("/v2/changes/preview", "changePreview", "ChangePreview"),
        ("/v2/changes/commit", "changeCommit", "Revision"),
        ("/v2/sketch/solve", "sketchSolve", "OperationResult"),
        ("/v2/workspace/capabilities", "workspaceCapabilities", "OperationResult"),
        ("/v2/projects/create", "projectCreate", "OperationResult"),
        ("/v2/projects/configure", "projectConfigure", "ChangePreview"),
        ("/v2/requirements/read", "requirementsRead", "OperationResult"),
        ("/v2/requirements/update", "requirementsUpdate", "ChangePreview"),
        ("/v2/projects/list", "projectList", "OperationResult"),
        ("/v2/projects/open", "projectOpen", "OperationResult"),
        ("/v2/projects/bundle", "projectBundle", "OperationResult"),
        ("/v2/projects/import", "projectImport", "OperationResult"),
        ("/v2/projects/clone", "projectClone", "OperationResult"),
        ("/v2/revisions/list", "revisionList", "OperationResult"),
        ("/v2/revisions/diff", "revisionDiff", "OperationResult"),
        ("/v2/revisions/branches", "revisionBranchList", "OperationResult"),
        ("/v2/revisions/branch", "revisionBranch", "OperationResult"),
        ("/v2/revisions/merge/preview", "revisionMergePreview", "ChangePreview"),
        ("/v2/revisions/restore", "revisionRestore", "ChangePreview"),
        ("/v2/model/tree", "modelTree", "OperationResult"),
        ("/v2/features/plan", "featurePlan", "OperationResult"),
        ("/v2/read", "revisionRead", "Revision"),
        ("/v2/sweep", "enclosureSweep", "SweepResult"),
        ("/v2/build", "revisionBuild", "Package"),
        ("/v2/artifact", "readChunk", "Chunk"),
        ("/v2/studies/define", "studyDefine", "OperationResult"),
        ("/v2/studies/submit", "studySubmit", "OperationResult"),
        ("/v2/studies/results", "studyResults", "OperationResult"),
        ("/v2/studies/materialize", "studyMaterialize", "OperationResult"),
        ("/v2/jobs/status", "jobStatus", "OperationResult"),
        ("/v2/jobs/list", "jobList", "OperationResult"),
        ("/v2/jobs/events", "jobEvents", "OperationResult"),
        ("/v2/jobs/cancel", "jobCancel", "OperationResult"),
        ("/v2/jobs/retry", "jobRetry", "OperationResult"),
        ("/v2/team/subsystem-draft", "subsystemDraft", "OperationResult"),
        ("/v2/team/subsystem-versions", "subsystemVersions", "OperationResult"),
        ("/v2/team/subsystem-submit", "subsystemSubmit", "OperationResult"),
        ("/v2/team/assembly-integrate", "assemblyIntegrate", "OperationResult"),
        ("/v2/team/assembly-candidates", "assemblyCandidates", "OperationResult"),
        ("/v2/team/assembly-decide", "assemblyDecide", "OperationResult"),
        ("/v2/team/assembly-promote", "assemblyPromote", "OperationResult"),
        ("/v2/team/session", "teamSession", "OperationResult"),
        ("/v2/team/invitations/redeem", "teamInviteRedeem", "OperationResult"),
        ("/v2/team/members", "projectMembers", "OperationResult"),
        ("/v2/team/access", "projectAccessUpdate", "OperationResult"),
        ("/v2/team/review", "reviewComment", "OperationResult"),
        ("/v2/team/audit", "auditList", "OperationResult"),
        ("/v2/geometry/query", "geometryQuery", "OperationResult"),
        ("/v2/geometry/measure", "geometryMeasure", "OperationResult"),
        ("/v2/analysis/tolerance", "toleranceEvaluate", "OperationResult"),
        ("/v2/geometry/resolve", "referenceResolve", "OperationResult"),
        ("/v2/review/issues", "issueList", "OperationResult"),
    ):
        req = refs[COMMANDS[name][0], "validation"]["$ref"].rsplit("/", 1)[1]
        paths[name] = {
            "post": {
                "operationId": op,
                "requestBody": {
                    "required": True,
                    "content": media({"$ref": "#/components/schemas/" + req}),
                },
                "responses": {
                    **responses(media({"$ref": "#/components/schemas/" + res})),
                    "403": {"description": "Operation is outside the project role"},
                    "404": {"description": "Unknown revision or artifact"},
                    "409": {"description": "Stale base or idempotency key conflict"},
                    "413": {"description": "Request exceeds 64 KiB"},
                    "422": {"description": "Invalid input or no eligible build"},
                    "503": {"description": "Unavailable worker or failed check"},
                },
            }
        }
    paths["/v2/workflow/attachments/{project}/{branch}/{filename}"] = {
        "put": {
            "operationId": "workflowAttachmentUpload",
            "parameters": [
                {"in": "path", "name": name, "required": True, "schema": {"type": "string"}}
                for name in ("project", "branch", "filename")
            ],
            "requestBody": {
                "required": True,
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                },
            },
            "responses": {
                "200": {"description": "Saved reference"},
                "413": {"description": "File exceeds 64 MiB"},
            },
        }
    }
    return {
        "openapi": "3.1.0",
        "info": {"title": "Outpace local study API", "version": "0.16.0"},
        "servers": [{"url": "http://127.0.0.1:8765"}],
        "security": [{"token": []}],
        "paths": paths,
        "components": {
            "securitySchemes": {"token": {"type": "http", "scheme": "bearer"}},
            "schemas": schemas,
        },
    }


if __name__ == "__main__":
    print(json.dumps(definition(), indent=2))
