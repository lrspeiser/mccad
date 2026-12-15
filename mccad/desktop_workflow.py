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
    if action == "engineering":
        from .design_review import LocalReview, local_review

        result = local_review(LocalReview.model_validate(request))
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
