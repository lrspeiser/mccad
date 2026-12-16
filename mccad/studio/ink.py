"""Local stroke-to-part ranking. No model downloads or network calls."""

import functools
import json
import math
from pathlib import Path


def features(points, box):
    x0, y0, x1, y1 = box
    x, y = zip(*points, strict=True)
    w, h = x1 - x0, y1 - y0
    sx, sy = max(x) - min(x), max(y) - min(y)
    dx = abs((max(x) + min(x) - x0 - x1) / (2 * w))
    dy = abs((max(y) + min(y) - y0 - y1) / (2 * h))
    rx = abs(math.log(sx / w))
    ry = abs(math.log(sy / h))
    area = abs(sum(a * d - b * c for (a, b), (c, d) in zip(points, points[1:] + points[:1]))) / 2
    return [
        1.0,
        dx + dy,
        max(dx, dy),
        rx + ry,
        max(rx, ry),
        abs(area / (sx * sy) - math.pi / 4),
        math.dist(points[0], points[-1]) / math.hypot(sx, sy),
    ]


@functools.lru_cache(1)
def model():
    return json.loads(Path(__file__).with_name("ink_model.json").read_text())


def rank(points, plan):
    """Score actual projected parts, ignoring client-reported hit labels."""
    if len(points) < 9:
        return None
    pts = [(840 * (u - 0.5), 840 * (0.5 - v)) for u, v in points]
    x, y = zip(*pts, strict=True)
    w, h = max(x) - min(x), max(y) - min(y)
    if min(w, h) < 10 or math.dist(pts[0], pts[-1]) > 0.36 * math.hypot(w, h):
        return None
    weights = model()["weights"]
    candidates = [
        ("battery", plan["battery"]["case"]),
        ("battery", plan["battery"]["box"]),
        *((f"module-{i}", b) for i, b in enumerate(plan["module_bounds"])),
        *((f"rail-{i}", b) for i, b in enumerate(plan["frame"])),
    ]
    scores = {}
    for name, box in candidates:
        f = features(pts, (box[0], box[1], box[3], box[4]))
        z = sum(a * b for a, b in zip(weights, f, strict=True))
        scores[name] = max(scores.get(name, 0), 1 / (1 + math.exp(min(500, -z))))
    best, other = sorted(scores, key=scores.get, reverse=True)[:2]
    if scores[best] < 0.88 or scores[best] - scores[other] < 0.32:
        return None
    return {"part": best, "score": round(scores[best], 5), "model": model()["name"]}
