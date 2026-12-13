"""Compare imported revisions with explicit ambiguity and geometry evidence."""

from collections import defaultdict

import numpy as np

from .assembly_edit import Digest
from .validation import Strict


class AssemblyMatch(Strict):
    before: Digest
    after: Digest


def product_token(row):
    # A supplier ID is authoritative only when the file provides one.
    value = row.get("supplier_id")
    return value.casefold().strip() if value else None


def geometry_token(meta, row):
    token = meta.get("geometry_signature")
    if token:
        return ("local", token)
    # Legacy caches have only placed bounds and tessellation size.
    # Treat them as supporting evidence and disclose their limitations.
    size = sorted(round(row["bounds"][i + 3] - row["bounds"][i], 3) for i in range(3))
    return ("legacy", meta["kind"], meta["triangles"], tuple(size))


def neighbors(rows):
    boxes = np.array([row["bounds"] for row in rows])
    if not len(boxes):
        return {}
    centers = (boxes[:, :3] + boxes[:, 3:]) / 2
    names = [row["names"][-1].casefold() for row in rows]
    signatures = {}
    for idx, row in enumerate(rows):
        distance = np.linalg.norm(centers - centers[idx], axis=1)
        pairs = sorted((round(float(d), 3), names[i]) for i, d in enumerate(distance) if i != idx)
        signatures[row["id"]] = tuple(pairs[:4])
    return signatures


def compare(before, after):
    """Return suggested mappings only. Ordinal IDs play no role in matching."""
    left = before["instances"]
    right = after["instances"]
    left_defs, right_defs = before["definitions"], after["definitions"]
    left_context = neighbors(left)
    right_context = neighbors(right)

    candidates = defaultdict(list)
    for row in right:
        candidates[row["names"][-1].casefold()].append(row)
        if token := product_token(row):
            candidates["supplier:" + token].append(row)

    proposals = {}
    ambiguous = {}
    missing = []
    for old in left:
        manufacturer = product_token(old)
        name = old["names"][-1].casefold()
        pool = candidates["supplier:" + manufacturer] if manufacturer else candidates[name]
        signature = geometry_token(left_defs[old["ref"]], old)
        path = [segment.casefold() for segment in old["names"]]
        scored = []
        for new in pool:
            new_signature = geometry_token(right_defs[new["ref"]], new)
            if signature[:1] == new_signature[:1] and signature != new_signature:
                continue
            reasons = ["supplier ID" if manufacturer else "component name"]
            new_path = [segment.casefold() for segment in new["names"]]
            if path == new_path:
                reasons.append("full source path")
            elif path[-2:] == new_path[-2:]:
                reasons.append("parent and component names")
            if signature == new_signature:
                reasons.append(
                    "local geometry signature"
                    if signature[0] == "local"
                    else "legacy shape dimensions and tessellation size"
                )
            pose_delta = np.max(np.abs(np.asarray(old["matrix"]) - new["matrix"]))
            if pose_delta < 1e-4:
                reasons.append("same installed pose")
            if left_context[old["id"]] and left_context[old["id"]] == right_context[new["id"]]:
                reasons.append("same local component neighborhood")
            if manufacturer or len(reasons) > 1:
                scored.append((len(reasons), new["id"], reasons))
        if not scored:
            missing.append(old["id"])
            continue
        highest = max(value[0] for value in scored)
        winners = [value for value in scored if value[0] == highest]
        if len(winners) == 1:
            _, key, reasons = winners[0]
            proposals[old["id"]] = {"target": key, "basis": reasons}
        else:
            ambiguous[old["id"]] = sorted(value[1] for value in winners)

    reverse = defaultdict(list)
    for key, data in proposals.items():
        reverse[data["target"]].append(key)
    for target, owners in reverse.items():
        if len(owners) > 1:
            for key in owners:
                del proposals[key]
                ambiguous[key] = [target]
    return {
        "before": before["source"],
        "after": after["source"],
        "suggested": proposals,
        "ambiguous": ambiguous,
        "unmatched": missing,
        "requires_approval": True,
    }


def match(request):
    from .assembly_edit import installed

    return compare(installed(request.before), installed(request.after))
