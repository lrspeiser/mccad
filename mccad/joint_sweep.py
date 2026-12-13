"""Conservative continuous clearance screens for imported assembly joints."""

from itertools import pairwise, product
from math import cos, hypot, pi, sin
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from .assembly_edit import Digest, installed, selected
from .assembly_layout import Joint, Keepout
from .broadphase import candidates
from .packages import save
from .qualification import publish
from .validation import Strict

CORNERS = np.array(list(product((False, True), repeat=3)))


class ContinuousSweep(Strict):
    source: Digest
    joints: list[Joint] = Field(min_length=1, max_length=20)
    keepouts: list[Keepout] = Field(min_length=1, max_length=60)
    intervals: int = Field(default=12, ge=1, le=80)
    requirement: Literal["screen"] = "screen"

    @model_validator(mode="after")
    def check_names(self):
        names = [row.name for row in self.joints] + [row.name for row in self.keepouts]
        if len(set(names)) != len(names):
            raise ValueError("joint and keep-out names must be unique")
        return self


def envelope(boxes, joint, lower, upper):
    boxes = np.asarray(boxes).reshape((-1, 2, 3))
    axis = np.asarray(joint.axis) / hypot(*joint.axis)
    if joint.kind == "slider":
        a, b = lower * axis, upper * axis
        result = np.c_[boxes[:, 0] + np.minimum(a, b), boxes[:, 1] + np.maximum(a, b)]
    else:
        origin = np.array(joint.origin_mm)
        vertices = (
            np.where(CORNERS[None, :, :], boxes[:, 1, None, :], boxes[:, 0, None, :]) - origin
        )
        parallel = (vertices @ axis)[..., None] * axis
        radial = vertices - parallel
        tangential = np.cross(axis, radial)
        angles = np.radians([lower, upper])
        left, right = map(float, angles)
        shapes = [parallel + radial * cos(q) + tangential * sin(q) for q in (left, right)]
        maximum = np.maximum(*shapes)
        minimum = np.minimum(*shapes)
        # Each coordinate follows a + b cos(theta) + c sin(theta).
        # Its extrema over an interval are at the ends or atan2(c,b)+k*pi.
        peaks = np.arctan2(tangential, radial)
        radius = np.hypot(radial, tangential)
        for offset, extreme, callback in (
            (0, parallel + radius, np.maximum),
            (pi, parallel - radius, np.minimum),
        ):
            angle = peaks + offset
            angle += 2 * pi * np.ceil((left - angle) / (2 * pi) - 1e-14)
            allowed = angle <= right + 1e-14
            if offset == 0:
                maximum = np.where(allowed, callback(maximum, extreme), maximum)
            else:
                minimum = np.where(allowed, callback(minimum, extreme), minimum)
        result = np.c_[minimum.min(axis=1) + origin, maximum.max(axis=1) + origin]
    # Keep the bounding comparison conservative at exact tangencies.
    return result + np.array([-1e-8, -1e-8, -1e-8, 1e-8, 1e-8, 1e-8])


def screen(tree, request):
    keepouts = np.array([k.minimum_mm + k.maximum_mm for k in request.keepouts])
    reports = []
    for joint in request.joints:
        group = selected(tree, joint.moving)
        boxes = np.array([row["bounds"] for row in group])
        div = np.linspace(joint.minimum, joint.maximum, request.intervals + 1)
        separation_by_keepout = np.full(len(request.keepouts), np.inf)
        pairs = set()
        segments = []
        for a, b in pairwise(div):
            region = envelope(boxes, joint, float(a), float(b))
            near = candidates(region, keepouts)
            close = np.maximum(
                np.maximum(
                    region[:, None, :3] - keepouts[None, :, 3:],
                    keepouts[None, :, :3] - region[:, None, 3:],
                ),
                0,
            )
            separation_by_keepout = np.minimum(
                separation_by_keepout, np.linalg.norm(close, axis=-1).min(axis=0)
            )
            found = [(group[i]["id"], request.keepouts[j].name) for i, j in np.argwhere(near)]
            pairs.update(found)
            segments.append({"start": float(a), "end": float(b), "candidate_pairs": len(found)})
        reports.append(
            {
                "joint": joint.name,
                "selection": joint.moving,
                "kind": joint.kind,
                "basis": joint.evidence,
                "intervals": segments,
                "moving_instances": len(group),
                "bounded_separation_mm": float(separation_by_keepout.min()),
                "keepouts": [
                    {
                        "name": keepout.name,
                        "bounded_separation_mm": float(gap),
                        "screen": "disjoint" if gap > 0 else "candidate_contact",
                    }
                    for keepout, gap in zip(request.keepouts, separation_by_keepout, strict=True)
                ],
                "potential_contacts": sorted(pairs)[:100],
                "unique_candidate_pairs": len(pairs),
                "screen": "disjoint" if not pairs else "candidate_contact",
            }
        )
    return {
        "source": request.source,
        "joints": reports,
        "method": "Continuous conservative sweep of occupied CAD AABB corners for each independent joint. Disjoint bounds prove separated geometry in the scoped motion. Overlapping envelopes require shape-level follow-up.",
    }


def sweep(request):
    bundle = screen(installed(request.source), request)

    def persist(root):
        save(root, "request.json", request.model_dump(mode="json"))
        save(root, "sweep.json", bundle)
        return {
            "source": request.source,
            "joints": len(bundle["joints"]),
            "disjoint": sum(row["screen"] == "disjoint" for row in bundle["joints"]),
        }

    return publish("assembly-sweep", persist)
