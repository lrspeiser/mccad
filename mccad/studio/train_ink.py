"""Reproducible logistic regression for ellipse-to-rectangle correspondence.
Train on jittered synthetic marker strokes. Keep real Studio conversations out of training.
"""

import json
import math
import random
from pathlib import Path

import numpy as np

from .ink import features


def examples(seed, n):
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        w, h = rng.uniform(55, 310), rng.uniform(55, 310)
        a, b = rng.uniform(0.40, 0.74) * w, rng.uniform(0.40, 0.74) * h
        x, y = rng.gauss(0, 0.067) * w, rng.gauss(0, 0.067) * h
        start = rng.random() * 2 * math.pi
        count = rng.randrange(14, 90)
        arc = rng.uniform(5.95, 6.55)
        pts = [
            (x + a * math.cos(t) * rng.gauss(1, 0.032), y + b * math.sin(t) * rng.gauss(1, 0.032))
            for t in (start + j * arc / count for j in range(count + 1))
        ]
        base = (-w / 2, -h / 2, w / 2, h / 2)
        rows.append([*features(pts, base), 1])
        dx, dy = rng.uniform(0.4, 1.8) * w, rng.uniform(-0.6, 0.6) * h
        if rng.randrange(2):
            dx, dy = dy * w / h, dx * h / w
        distractor = (dx - w / 2, dy - h / 2, dx + w / 2, dy + h / 2)
        rows.append([*features(pts, distractor), 0])
        scale = rng.choice([0.27, 0.43, 2.2, 3.0])
        rows.append([*features(pts, tuple(scale * t for t in base)), 0])
        rows.append([*features(pts[: count // 2], base), 0])
    matrix = np.asarray(rows)
    return matrix[:, :-1], matrix[:, -1]


def train():
    x, y = examples(733, 4000)
    beta = np.zeros(x.shape[1])
    for _ in range(18):
        p = 1 / (1 + np.exp(np.clip(-x @ beta, -500, 500)))
        reg = np.eye(len(beta)) * 0.09
        grad = x.T @ (p - y) + reg @ beta
        beta -= np.linalg.solve((x.T * (p * (1 - p))) @ x + reg, grad)
    weights = beta.round(8).tolist()
    test, truth = examples(342, 1000)
    predicted = 1 / (1 + np.exp(-test @ weights)) >= 0.88
    return {
        "name": "Ink match v1",
        "weights": weights,
        "training_pairs": len(x),
        "synthetic_holdout": {
            "pairs": len(test),
            "false_accept": int(sum(predicted & (truth == 0))),
            "miss": int(sum(~predicted & (truth == 1))),
        },
    }


if __name__ == "__main__":
    path = Path(__file__).with_name("ink_model.json")
    path.write_text(json.dumps(train(), indent=2) + "\n")
