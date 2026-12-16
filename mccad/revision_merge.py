"""Three-way merging of normalized CAD source and revision intent."""

import json

from pydantic import TypeAdapter

from .project_intent import ProjectIntent
from .revision_graph import ancestry, require_record
from .revisions import Conflict, Source, compose_record, prepare
from .study import digest

ABSENT = object()
MAX_CONFLICTS = 128
VECTORS = {"origin", "point_mm", "size"}


class MergeConflict(Conflict):
    def __init__(self, code, common, conflicts=(), count=0):
        self.details = {
            "status": "conflict",
            "code": code,
            "common_base": common,
            "conflicts": list(conflicts),
            "conflict_count": count,
        }
        super().__init__(code)


def common_base(db, project, ours, theirs):
    left = ancestry(db, project, ours)
    right = ancestry(db, project, theirs)
    if theirs in left:
        raise MergeConflict("SOURCE_ALREADY_INTEGRATED", theirs)
    shared = left.keys() & right.keys()
    older = {parent for key in shared for parent in left[key]}
    heads = sorted(shared - older)
    if not heads:
        raise MergeConflict("NO_COMMON_ANCESTOR", None)
    if len(heads) != 1:
        error = MergeConflict("AMBIGUOUS_COMMON_ANCESTOR", None)
        error.details["candidates"] = heads[:MAX_CONFLICTS]
        raise error
    return require_record(db, project, heads[0])


def pointer(path):
    return "/" + "/".join(str(key).replace("~", "~0").replace("/", "~1") for key in path)


def visible(value):
    if value is ABSENT:
        return {"present": False}
    if len(json.dumps(value, ensure_ascii=False)) > 800:
        return {"present": True, "sha256": digest(value)}
    return {"present": True, "value": value}


class FieldMerge:
    def __init__(self, resolutions, cut_tools=()):
        self.cut_tools = cut_tools
        self.resolutions = resolutions
        self.used = set()
        self.conflicts = []
        self.count = 0

    def choose(self, path, base, target, source):
        key = pointer(path)
        values = {"base": base, "target": target, "source": source}
        if key in self.resolutions:
            self.used.add(key)
            return values[self.resolutions[key]]
        self.count += 1
        if len(self.conflicts) < MAX_CONFLICTS:
            self.conflicts.append(
                {"path": key, **{name: visible(value) for name, value in values.items()}}
            )
        return target

    def merge(self, path, base, target, source):
        if target == source or source == base:
            return target
        if target == base:
            return source
        if (
            len(path) == 4
            and path[:3] == ("source", "graph", "features")
            and path[3] in self.cut_tools
        ):
            # A location and a diameter can be independent JSON fields on the
            # same machined surface. Preserve either authored tool as a unit.
            return self.choose(path, base, target, source)
        if all(isinstance(item, dict) for item in (base, target, source)):
            result = {}
            for key in sorted(base.keys() | target.keys() | source.keys()):
                value = self.merge(
                    (*path, key),
                    base.get(key, ABSENT),
                    target.get(key, ABSENT),
                    source.get(key, ABSENT),
                )
                if value is not ABSENT:
                    result[key] = value
            return result
        if all(isinstance(item, list) for item in (base, target, source)):
            if path[-1] in VECTORS and len(base) == len(target) == len(source):
                return [
                    self.merge((*path, index), *values)
                    for index, values in enumerate(zip(base, target, source, strict=True))
                ]
            if path[-1] == "steps":
                return self.steps(path, base, target, source)
        return self.choose(path, base, target, source)

    def steps(self, path, base, target, source):
        # Stack steps have stable IDs. A reorder can coexist with a change to one named step.
        pairs = [{step["id"]: step for step in rows} for rows in (base, target, source)]
        orders = [list(rows) for rows in pairs]
        if pairs[0].keys() != pairs[1].keys() or pairs[0].keys() != pairs[2].keys():
            return self.choose(path, base, target, source)
        if orders[1] == orders[2] or orders[2] == orders[0]:
            order = orders[1]
        elif orders[1] == orders[0]:
            order = orders[2]
        else:
            order = self.choose((*path, "@order"), *orders)
        return [self.merge((*path, key), *(rows[key] for rows in pairs)) for key in order]


def merge_records(db, request, target, source):
    base = common_base(db, request.project, target["revision"], source["revision"])
    tools = {
        feature["tool"]
        for record in (base, target, source)
        for feature in record["plan"]["model"]["features"].values()
        if feature["op"] == "cut"
    }
    merge = FieldMerge(request.resolutions, tools)
    old, ours, theirs = (record["source"] for record in (base, target, source))
    if (
        len({item["kind"] for item in (old, ours, theirs)}) > 1
        and old != ours
        and old != theirs
        and ours != theirs
    ):
        merged = merge.choose(("source",), old, ours, theirs)
    else:
        merged = merge.merge(("source",), old, ours, theirs)
    metadata = merge.merge(
        ("metadata",), *(record.get("metadata", ABSENT) for record in (base, target, source))
    )
    if unknown := request.resolutions.keys() - merge.used:
        raise ValueError(f"UNKNOWN_MERGE_RESOLUTION: {min(unknown)} is not a conflict")
    if merge.conflicts:
        raise MergeConflict("MERGE_FIELDS_CONFLICT", base["revision"], merge.conflicts, merge.count)
    authored = None if metadata is ABSENT else ProjectIntent.model_validate(metadata).model_dump()
    normalized, plan = prepare(TypeAdapter(Source).validate_python(merged), metadata=authored)
    return compose_record(request.project, target, normalized, plan, authored) | {
        "merge_parent": source["revision"],
    }
