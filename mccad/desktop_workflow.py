"""Use the same project workflow operations from the native window."""

import json
import sys

from .design_workflow import (
    AttachmentName,
    AttachmentRemove,
    WorkflowNotes,
    upload_attachment,
    workflow_attachment_remove,
    workflow_save_notes,
)
from .packages import materialize
from .project_timeline import ProjectTimeline, project_timeline
from .revisions import Materialize


def main():
    request = json.load(sys.stdin)
    action = request.pop("action")
    if action == "project_connections":
        from .project_sources import configure

        result = configure(request, sys.argv[1] if len(sys.argv) == 2 else None)
    elif action == "grotto":
        from .sharing.network import GrottoRequest, grotto_project

        result = grotto_project(GrottoRequest.model_validate(request["grotto"]))
    elif action == "sharing":
        from .sharing.service import SharingRequest, project_share

        result = project_share(SharingRequest.model_validate(request["sharing"]))
    elif action == "design_copy":
        import asyncio

        from .design_copy import DesignCopy, copy_design

        result = asyncio.run(copy_design(DesignCopy.model_validate(request)))
    elif action == "libraries":
        from .viewer import ViewerLibraries, viewer_libraries

        result = viewer_libraries(ViewerLibraries.model_validate(request))
    elif action == "empty_trash":
        import os
        from pathlib import Path

        from .api import outputs
        from .trash import empty_trash

        result = empty_trash(outputs(), Path(os.environ["MCCAD_STUDIO_DIR"]), **request)
    elif action == "engineering":
        from .design_review import LocalReview, local_review

        result = local_review(LocalReview.model_validate(request))
    elif action == "goal_video":
        from .goals import GoalRef, goal_video

        result = {"run": goal_video(GoalRef.model_validate(request))["run"]}
    elif action == "robot_inputs":
        from .robot_inputs import RobotHistory, robot_inputs

        result = robot_inputs(RobotHistory.model_validate(request))
    elif action == "robot_compare":
        from .robot_compare import RobotComparison, robot_compare

        result = {"run": robot_compare(RobotComparison.model_validate(request))["run"]}
    elif action == "drawing_step":
        from .step_board import StepBoard, drawing_step

        result = drawing_step(StepBoard.model_validate(request))
    elif action == "drawing_inspect":
        from .drawing import DrawingRef, drawing_inspect

        result = drawing_inspect(DrawingRef.model_validate(request))
    elif action == "sketch":
        from .sketch_chat import SketchInput, sketch_submit

        result = sketch_submit(SketchInput.model_validate(request))
    elif action == "picture":
        from uuid import uuid4

        from .picture import ImagePreview, image_to_cad

        command = ImagePreview.model_validate(request | {"key": "picture-" + uuid4().hex})
        preview = image_to_cad(command)
        result = {
            name: preview[name]
            for name in ("run", "revision", "handle", "can_commit", "image_check")
        }
    elif action == "picture_apply":
        from .change import Accept, accept

        result = accept(Accept.model_validate(request))
    elif action == "make":
        from .make import MakeRequest, make_action

        result = make_action(MakeRequest.model_validate(request))
    elif action == "print_bed":
        from .print_bed import LocalPrintBed, desktop_print_bed

        result = desktop_print_bed(LocalPrintBed.model_validate(request))
    elif action == "parts":
        from .project_parts import LocalPartsRequest, desktop_parts

        result = desktop_parts(LocalPartsRequest.model_validate(request))
    elif action == "timeline":
        result = project_timeline(ProjectTimeline.model_validate(request))
    elif action == "history_view":
        view = materialize(Materialize.model_validate(request))
        result = {"run": view["run"], "geometry": view.get("geometry")}
    elif action == "notes":
        result = workflow_save_notes(WorkflowNotes.model_validate(request))
    elif action == "remove":
        result = workflow_attachment_remove(AttachmentRemove.model_validate(request))
    elif action == "attach" and len(sys.argv) == 2:
        with open(sys.argv[1], "rb") as source:
            from .design_workflow import MAX_ATTACHMENT

            result = upload_attachment(
                AttachmentName.model_validate(request), source.read(MAX_ATTACHMENT + 1)
            )
    else:
        raise ValueError("Unknown workflow action")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"error": str(error)}))
