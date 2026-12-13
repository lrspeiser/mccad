"""Page stable native feature IDs and compile edits without running the CAD kernel."""

from collections import defaultdict

from pydantic import Field

from .revisions import Conflict, Read, Write, load, trial_record
from .study import digest


class ModelTree(Read):
    cursor: int = Field(default=0, ge=0, le=18_000)
    limit: int = Field(default=32, ge=1, le=100)


def feature_nodes(name, feature, dimensions=(), bindings=()):
    key = f"feature.{name}"
    op = feature["op"]
    fields = {
        "cut": ("stock", "tool"),
        "fuse": ("left", "right"),
        "intersect": ("left", "right"),
        "mirror": ("source",),
    }
    dependencies = [f"feature.{feature[field]}" for field in fields.get(op, ())]
    if op != "feature_stack":
        yield {
            "id": key,
            "kind": "feature",
            "op": op,
            "depends_on": dependencies,
            **({"dimensions": dimensions} if dimensions else {}),
            **({"parameter_bindings": bindings} if bindings else {}),
        }
        return

    previous = base = f"feature.{feature['base']}"
    stages = []
    for step in feature["steps"]:
        path = f"{key}.{step['id']}"
        operation = step["operation"]
        inputs = [previous]
        if tool := operation.get("tool"):
            inputs.append(f"feature.{tool}")
        if datum := operation.get("datum"):
            inputs.append(base if datum == "base" else f"{key}.{datum}")
        stages.append(
            {
                "id": path,
                "kind": "step",
                "op": operation["kind"],
                "parent": key,
                "suppressed": step["suppressed"],
                "depends_on": list(dict.fromkeys(inputs)),
            }
        )
        if not step["suppressed"]:
            previous = path
    yield {"id": key, "kind": "feature", "op": op, "depends_on": [previous]}
    yield from stages


def page_tree(request: ModelTree):
    record = load(request)
    plan = record["plan"]
    graph = plan["model"]
    bindings = defaultdict(list)
    for name, binding in sorted(record.get("metadata", {}).get("parameter_bindings", {}).items()):
        bindings[binding["feature"]].append({"id": name, **binding})
    nodes = []
    for name in plan["order"]:
        nodes.extend(
            feature_nodes(
                name,
                graph["features"][name],
                plan.get("formed_dimensions", {}).get(name),
                bindings[name],
            )
        )
    for name, part in graph["parts"].items():
        nodes.append(
            {
                "id": f"part.{name}",
                "kind": "part",
                "depends_on": [
                    f"feature.{part['body']}",
                ],
            }
        )
    for name in plan["frame_poses"]:
        parent = graph["frames"][name].get("parent")
        nodes.append(
            {
                "id": f"frame.{name}",
                "kind": "frame",
                "depends_on": [
                    f"frame.{parent}",
                ]
                if parent
                else [],
            }
        )
    for name, occurrence in graph["occurrences"].items():
        inputs = [f"part.{occurrence['part']}"]
        if frame := occurrence.get("frame"):
            inputs.append(f"frame.{frame}")
        nodes.append({"id": f"occurrence.{name}", "kind": "occurrence", "depends_on": inputs})
    end = request.cursor + request.limit
    return {
        "project": request.project,
        "revision": record["revision"],
        "nodes": nodes[request.cursor : end],
        "next_cursor": end if end < len(nodes) else None,
    }


def feature_plan(request: Write):
    try:
        record = trial_record(request)
    except Conflict:
        raise
    except ValueError as exc:
        return {
            "status": "invalid",
            "project": request.project,
            "base": request.base,
            "diagnostic": str(exc),
        }
    return {
        "status": "compiled",
        "project": request.project,
        "base": record["parent"],
        "proposed_revision": digest(record),
        "changed": record["changed"],
    }
