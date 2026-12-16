"""Preserve completed exact trials without granting authority to commit them."""

import json

from .api import worker
from .packages import publish_files, save


def clashes(root):
    props = json.loads((root / "properties.json").read_bytes())
    rows = [
        {
            "code": "SOLID_INTERFERENCE",
            "occurrences": [c["a"], c["b"]],
            "volume_mm3": c["volume_mm3"],
        }
        for c in props.get("interferences", [])
    ]
    file = root / "vendor-fit.json"
    if file.exists():
        names = list(json.loads((root / "plan.json").read_bytes())["model"]["occurrences"])
        for item in json.loads(file.read_bytes())["unexpected"]:
            rows.append(
                {
                    "code": "MODULE_INTERFERENCE",
                    "occurrences": [
                        names[item["frame_index"]],
                        f"{item['corner']}-x2-{item['body']}",
                    ],
                    "volume_mm3": item["volume_mm3"],
                }
            )
    return rows


def retain(request, attempt, root, built):
    if not (root / "robot.glb").is_file() and not (root / "assembly.glb").is_file():
        worker("model_view", root)
    issues = clashes(root)
    save(root, "trial.json", attempt)
    save(root, "brief.json", request.model_dump())
    result = publish_files(
        root,
        {
            **built,
            "status": "preview",
            "iteration_phase": "fit",
            "can_commit": False,
            "project": request.project,
            "base": request.base,
            "label": "Rejected · " + ", ".join(attempt["failed"])[:105],
            "rejected": attempt["failed"],
            "issues": issues,
            "interference_count": len(issues),
        },
    )
    return {k: result[k] for k in ("run", "handle", "label", "issues", "can_commit")}
