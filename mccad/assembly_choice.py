"""Compose versioned CAD deltas against their original parent. Never move any head."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field, TypeAdapter

from . import integration
from .api import outputs, worker
from .delivery import signed_bytes
from .design_copy import DesignCopy, DesignPin, load_design, stage_design
from .native_assembly import Pair
from .project_chat import ProjectChatList, list_project_chats, read_saved
from .project_parts import Token, stored_result
from .revision_merge import FieldMerge


class AssemblyChoice(DesignCopy):
    selections: list[DesignPin] = Field(max_length=24)
    clearances: list[Pair] = Field(default_factory=list, max_length=128)


def projects():
    result = {}
    offset = 0
    while offset is not None:
        page = list_project_chats(ProjectChatList(limit=100, offset=offset))
        for row in page["projects"]:
            result[row["project"], row["branch"]] = row
        offset = page["next_offset"]
    return result


def origin(index, owner, selected):
    seen = set()
    current = selected
    while current in index and current != owner and current not in seen:
        seen.add(current)
        link = index[current].get("designLink") or {}
        parent = (link.get("project"), link.get("branch"))
        if not link.get("run") or parent not in index:
            break
        run = TypeAdapter(Token).validate_python(link["run"])
        if parent == owner and link.get("kind") == "subsystem":
            return current, run
        if link.get("kind") != "prototype":
            break
        _, manifest = stored_result(run)
        if (manifest.get("project"), manifest.get("branch", "main")) != parent:
            raise ValueError("This prototype no longer matches its parent.")
        current = parent
    raise ValueError(
        "Select a linked subsystem or one of its copied prototypes from this assembly."
    )


def combine(request, review=None):
    index = projects()
    owner = (request.project, request.branch)
    if owner not in index:
        raise ValueError("Reopen the parent design before combining versions.")
    trash = read_saved(outputs() / "desktop" / "file-trash.json") or {}
    hidden = {r.get("id") for r in trash.get("entries", []) if isinstance(r, dict)}

    def checked(pin):
        if "review/" + pin.run in hidden:
            raise ValueError("Restore the selected CAD version from Trash first.")
        source, metadata = load_design(pin)
        if source.get("kind") != "custom.v1" or len(source["graph"]["occurrences"]) < 2:
            raise ValueError("Choose an editable multi-part assembly.")
        return source, metadata

    parent, metadata = checked(request)
    if review is not None:
        review["index"] = index
        review["roles"] = []
    merged = parent
    used = set()
    changes = []
    for pin in request.selections:
        selected = (pin.project, pin.branch)
        group, run = origin(index, owner, selected)
        submission = index[selected]["designLink"]
        if "submittedRuns" in submission and pin.run not in submission["submittedRuns"]:
            raise ValueError("This version is private. Submit it from its subsystem chat first.")
        if group in used:
            raise ValueError("Choose only one version per subsystem.")
        used.add(group)
        _, manifest = stored_result(run)
        base, _ = checked(
            DesignPin(
                project=request.project,
                branch=request.branch,
                run=run,
                revision=manifest["revision"],
            )
        )
        variant, _ = checked(pin)
        if review is not None:
            link = index[group]["designLink"]
            goal = (
                link.get("purpose") or ""
            ).strip() or "Check the mounting, alignment and operation of " + (
                index[group].get("title") or group[0]
            )
            spec = integration.Goals.model_validate(
                submission.get("reviewGoals") or link.get("reviewGoals") or {"goal": goal[:1000]}
            )
            review["roles"].append(
                {
                    "subsystem": group[0] + "/" + group[1],
                    "title": index[group].get("title") or group[0],
                    "owner": "local",
                    "goals": spec.model_dump(),
                    "placements": read_plan(pin.run)["placements"],
                }
            )
        graph = variant["graph"]
        for table in ("occurrences", "mates"):
            removed = base["graph"].get(table, {}).keys() - graph.get(table, {}).keys()
            if removed:
                raise ValueError(
                    f"Missing {table} in this version: {', '.join(sorted(removed)[:3])}. Check the connections first."
                )
        merge = FieldMerge({}, base["graph"]["features"].keys() | graph["features"].keys())
        merged = merge.merge(("source",), base, merged, variant)
        if merge.count:
            conflict = merge.conflicts[0]["path"].split("/")[-1]
            raise ValueError(
                f"Different edits to {conflict}. Choose another version or keep that subsystem as shown in the parent."
            )
        changed = [
            k
            for table in ("features", "parts", "occurrences", "mates")
            for k in sorted(graph.get(table, {}).keys() | base["graph"].get(table, {}).keys())
            if graph.get(table, {}).get(k) != base["graph"].get(table, {}).get(k)
        ]
        name = index[selected].get("title") or pin.project
        detail = ", ".join(changed[:4]) or "as originally copied"
        changes.append(f"{name} · {detail}" + (f" +{len(changed) - 4}" if len(changed) > 4 else ""))
    check_connections(parent["graph"], merged["graph"])
    return merged, metadata, changes


def check_connections(before, after):
    """Keep existing connected components intact and catch newly floating parts."""

    def components(graph):
        sets = {name: {name} for name in graph["occurrences"]}
        for mate in graph.get("mates", {}).values():
            if mate.get("check_only"):
                continue
            a, b = mate["parent"]["occurrence"], mate["child"]["occurrence"]
            if a not in sets or b not in sets:
                raise ValueError("A connection references a missing part.")
            joined = sets[a] | sets[b]
            for name in joined:
                sets[name] = joined
        return sets

    old, new = components(before), components(after)
    for name, group in old.items():
        if not group <= new.get(name, set()):
            raise ValueError(
                f"Lost a connection at {name}. Check this subsystem’s mounting points."
            )
    for name in new.keys() - old.keys():
        if new[name].isdisjoint(old):
            raise ValueError(
                f"{name} has no connection to the assembly. Add a mate before combining."
            )


def read_plan(run):
    root, manifest = stored_result(run)
    return json.loads(signed_bytes(root, manifest, "plan.json"))


def motion(root, manifest, pairs=None):
    with TemporaryDirectory() as folder:
        dest = Path(folder)
        for name in manifest["sha256"]:
            if name in {"plan.json", "assembly.step"} or (
                name.startswith("part-") and name.endswith(".step") and Path(name).name == name
            ):
                (dest / name).write_bytes(signed_bytes(root, manifest, name))
        if pairs:
            (dest / "clearances.json").write_text(json.dumps(pairs))
        return json.loads(worker("assembly_motion_worker", dest, timeout_s=180))


def blocked(summary, *details):
    return {"status": "blocked", "summary": summary, "details": list(details)}


def overlap(a, b, volume):
    return f"{a} × {b} · {volume:.4g} mm³ overlap".replace("_", " ")


def motion_report(result, manifest, changes):
    if hit := result.get("collision"):
        return blocked(
            "Collision during motion · " + result["at"],
            overlap(hit["a"], hit["b"], hit["volume_mm3"]),
            *changes,
        )
    if result["skipped"]:
        return blocked(
            "Motion incomplete. Check travel limits and joint count.", *result["skipped"]
        )
    if not result["count"] and (manifest.get("mates") or {}).get("degrees_of_freedom"):
        return blocked("Moving joints have no sampled travel. Check the motion limits.")
    coverage = f"{result['count']} sampled poses" if result["count"] else "static fit only"
    summary = f"{manifest['solids']} solids · {coverage} · no overlaps found"
    measured = result.get("clearances", [])
    gaps = [
        f"{p['first']} × {p['second']} · {p['distance_mm']:.4g} mm ({p['minimum_mm']:g} mm required) · {p['at']}"
        for p in measured
    ]
    failed = [text for text, p in zip(gaps, measured, strict=True) if not p["passed"]]
    if failed:
        return blocked("Minimum clearance failed", *failed, *changes) | {"clearances": measured}
    if gaps:
        summary += f" · {len(gaps)} gap checks passed"
    else:
        summary += " · no service gaps specified"
    return {
        "status": "checked",
        "summary": summary,
        "clearances": measured,
        "details": [*gaps, *result["checks"], *changes, *manifest["warnings"]],
    }


async def compose(request):
    try:
        review = {}
        with integration.transaction() as db:
            previous = integration.latest(db, request.project, request.branch)
        source, metadata, changes = combine(request, review)
        pairs = integration.checked_pairs(
            [p.model_dump() for p in request.clearances]
            + [p for r in review["roles"] for p in r["goals"]["clearances"]]
        )
        seed = await stage_design(request.title, source, metadata)
        option = seed["option"]
        root, manifest = stored_result(option["id"])
        clashes = [
            overlap(*i["occurrences"], i["volume_mm3"])
            for i in option["issues"]
            if i.get("code") == "SOLID_INTERFERENCE"
        ]
        if clashes:
            return blocked(
                "1 collision at rest"
                if len(clashes) == 1
                else f"{len(clashes)} collisions at rest",
                *clashes,
                *changes,
            )
        if not option.get("ready") or manifest.get("interference_count") or option["issues"]:
            return blocked(
                "Check the connections and fit before combining.",
                *[i.get("code", "Unresolved issue") for i in option["issues"]],
            )
        result = await asyncio.to_thread(motion, root, manifest, pairs)
        report = motion_report(result, manifest, changes)
        if report["status"] == "blocked":
            return report
        if review["roles"]:
            before = read_plan(request.run)
            after = read_plan(option["id"])
            roles = [integration.impacts(before, after, r) for r in review["roles"]]
            pins = []
            for pin in [request, *request.selections]:
                row = review["index"][pin.project, pin.branch]
                pins.append(
                    {
                        "project": pin.project,
                        "branch": pin.branch,
                        "run": pin.run,
                        "revision": pin.revision,
                        "head": row.get("revision"),
                        "link": row.get("designLink"),
                    }
                )
            report["review"] = integration.register(
                project=request.project,
                branch=request.branch,
                base=request.revision,
                revision=option["revision"],
                run=option["id"],
                summary=report["summary"],
                roles=roles,
                kind="desktop",
                previous=previous,
                candidateProject=seed["project"],
                pins=pins,
                clearances=report["clearances"],
                manifests=integration.manifest_hashes([option["id"], *[p["run"] for p in pins]]),
            )
        return report | {"seed": seed}
    except (ValueError, RuntimeError) as exc:
        return blocked("Couldn’t verify this combination.", str(exc)[:360])
