"""Non-committing KitBot forecasts. Only the full CAD tools may create a revision."""

import functools
import json
import re
import time
import uuid
from pathlib import Path

from .design import layout


def vendor_change(text):
    normalized = " ".join(text.lower().split())
    if re.search(
        r"\b(?:don't|do not|without|avoid|why|compare|inspect|review|explain|could|should|if(?! it passes)|instead of)\b",
        normalized,
    ):
        return None
    if not re.search(
        r"\b(?:switch|swap|use|convert|build|fit|replace|install|change|try|make|go with|move to)\b",
        normalized,
    ):
        return None
    matches = []
    for vendor, pattern in (
        ("rev", r"\bmax[\s-]*swerve\b|\brev\b(?!\s*\d)"),
        ("x2i", r"\bx[\s-]*2i\b"),
        ("x2", r"\bx[\s-]*2\b"),
    ):
        if re.search(pattern, normalized):
            matches.append(vendor)
    return matches[0] if len(matches) == 1 else None


@functools.lru_cache(maxsize=4)
def catalog(name):
    if name not in {"kitbot", "rev", "x2", "x2i"}:
        raise ValueError("Unsupported component")
    return json.loads((Path(__file__).parent / "assets" / (name + ".json")).read_text())


def forecast(s, text):
    vendor = vendor_change(text)
    if vendor is None:
        return None
    kit = catalog("kitbot")
    module = catalog(vendor)
    before = next((r for r in s["revisions"] if r["id"] == s["active"]), None)
    p = dict(before["parameters"] if before else kit["base"])
    p.update(
        vendor=vendor, corner_cutback=2 * module["interface"]["offset"] if vendor == "rev" else 0.0
    )
    return project(s, p)


def project(s, p):
    kit, module = catalog("kitbot"), catalog(p["vendor"])
    plan = layout(p, reference=(kit, module))
    plan.pop("interface")
    return {
        "key": uuid.uuid4().hex,
        "parent": s["active"] or 0,
        "parameters": p,
        "plan": plan,
        "created": time.time(),
        "tray_span": kit["span"],
        "module_span": module["span"],
        "sources": [kit["sha256"], module["sha256"]],
        "provisional": True,
    }
