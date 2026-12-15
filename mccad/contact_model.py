"""Contact experiments and SI-unit adapter for the isolated native DEM solver."""

import json
import math
import subprocess
from concurrent.futures import ThreadPoolExecutor
from statistics import mean, median

import numpy as np

from .dynamic_studies import Compliance
from .packages import save
from .revisions import model_binary


def solve(cases):
    payload = json.dumps(cases, allow_nan=False, separators=(",", ":"))
    if len(payload) > 1048576:
        raise ValueError("Contact batch exceeds the solver size limit")
    res = subprocess.run(
        [str(model_binary()), "--contact-3d"],
        input=payload,
        check=False,
        capture_output=True,
        timeout=120,
        env={},
        text=True,
    )
    if res.returncode:
        raise ValueError("Contact solve failed. " + res.stderr.strip()[:190])
    result = json.loads(res.stdout)
    if not isinstance(result, list) or len(result) != len(cases):
        raise ValueError("Incomplete native response")
    return result


def batch(inputs):
    groups = [inputs[i : i + 28] for i in range(0, len(inputs), 28)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        return [r for result in pool.map(solve, groups) for r in result]


def defaults(d, m):
    return {
        "diameter": d,
        "mass": m.mass_kg,
        "force_10": m.force_at_ten_percent_n,
        "exponent": m.exponent,
        "damping": m.damping_ratio,
        "mu": m.sliding_mu,
        "roll": m.rolling_ratio,
        "speed": 0.0,
        "bias": 0.0,
        "roller_ratio": 1.0,
        "roller_radius": 0.2 * d,
        "roller_y": d,
        "crown": 0.0,
        "torque": 0.0,
        "turn": d,
        "outlet": d,
        "finish": 2 * d,
        "half_width": d,
        "drum_half": d * 0.3,
        "height": d,
        "thickness": 0.02 * d,
        "walls": [],
        "positions": [[0.0, 0.0, d / 2]],
        "initial": 0.0,
        "drop": 0.0,
        "dt": 0.0005,
        "duration": 1.0,
        "station": d,
        "record": False,
    }


def identify(cfg, root):
    d = cfg.diameter_mm * 0.001
    x, y = np.transpose(cfg.force_curve)
    if x.max() > 0.32 * cfg.diameter_mm or len(set(x)) < 3 or any(np.diff(y[np.argsort(x)]) <= 0):
        raise ValueError("Use increasing single-contact load data below 32% indentation")
    if any(a <= b or a > 5 * cfg.diameter_mm for a, b in cfg.rebounds):
        raise ValueError(
            "Use a smaller rebound than release, with a release height within five diameters"
        )
    power, intercept = np.polyfit(np.log(x / (100 * d)), np.log(y), 1)
    if not 0.99999 <= power <= 3.00001:
        raise ValueError("Force curve outside supported compression law")
    m = Compliance(
        mass_kg=cfg.mass_kg,
        force_at_ten_percent_n=math.exp(intercept),
        exponent=min(max(float(power), 1.0), 3.0),
        damping_ratio=0.35,
        sliding_mu=median(y / x for x, y in cfg.pulls),
        rolling_ratio=median(y / x for x, y in cfg.rolling_pulls),
    )
    base = defaults(d, m)

    def scan(values):
        candidates = [
            base
            | {
                "drop": a * 0.001,
                "damping": float(v),
                "duration": max(0.6, 2.3 * math.sqrt(0.002 * a / 9.81) + 0.25),
            }
            for v in values
            for a, b in cfg.rebounds
        ]
        response = batch(candidates)
        predicted = np.array([r["rebound"] * 1000 for r in response]).reshape(len(values), -1)
        losses = np.abs(predicted - np.array(cfg.rebounds)[:, 1]).mean(axis=1)
        best = int(losses.argmin())
        return float(values[best]), float(losses[best]), predicted[best].tolist()

    v, _, _ = scan(np.linspace(0.02, 1.2, 24))
    m.damping_ratio, error, est = scan(np.linspace(max(0.001, v - 0.055), v + 0.055, 21))
    force = m.force_at_ten_percent_n * (x / (100 * d)) ** m.exponent
    result = {
        "material": m.model_dump(),
        "diameter_mm": cfg.diameter_mm,
        "provenance": cfg.provenance,
        "force_rmse_n": float(np.sqrt(mean((force - y) ** 2))),
        "rebound_mae_mm": error,
        "rebound_predictions_mm": est,
        "scope": "Empirical normal compression, dashpot and effective traction coefficients. Fit residuals use the same observations. No internal stress or permanent damage prediction.",
    }
    save(root, "material.json", result)
    return result
