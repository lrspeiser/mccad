"""Process-model propagation for a declared linear dimension chain."""

import math
from dataclasses import dataclass
from statistics import NormalDist

import numpy as np

NORMAL_95 = NormalDist().inv_cdf(0.975)
SQRT2 = math.sqrt(2)


def normal_probability(lower, upper, mean, sigma):
    if sigma == 0:
        return float(lower <= mean <= upper)
    left = (lower - mean) / (sigma * SQRT2)
    right = (upper - mean) / (sigma * SQRT2)
    if left >= 0:
        value = (math.erfc(left) - math.erfc(right)) / 2
    elif right <= 0:
        value = (math.erfc(-right) - math.erfc(-left)) / 2
    else:
        value = (math.erf(right) - math.erf(left)) / 2
    return max(0.0, min(1.0, value))


def wilson(hits, size):
    p = hits / size
    z2 = NORMAL_95**2
    center = (p + z2 / (2 * size)) / (1 + z2 / size)
    radius = NORMAL_95 * math.sqrt(p * (1 - p) / size + z2 / (4 * size**2)) / (1 + z2 / size)
    return [max(0.0, center - radius), min(1.0, center + radius)]


def moments(quantity):
    process = quantity.process
    low, high = quantity.lower_offset_mm, quantity.upper_offset_mm
    if process is None:
        return 0.0, 0.0
    if process.distribution == "normal":
        return process.mean_offset_mm, process.sigma_mm
    if process.distribution == "uniform":
        return (low + high) / 2, (high - low) / math.sqrt(12)
    mode = process.mode_offset_mm
    return (low + high + mode) / 3, math.sqrt(
        ((high - low) ** 2 + (mode - low) ** 2 + (high - mode) ** 2) / 36
    )


def sample_offsets(quantity, rng, count):
    process = quantity.process
    low, high = quantity.lower_offset_mm, quantity.upper_offset_mm
    if process is None:
        return np.zeros(count)
    if process.distribution == "normal":
        return rng.normal(process.mean_offset_mm, process.sigma_mm, count)
    if process.distribution == "uniform":
        return rng.uniform(low, high, count)
    return rng.triangular(low, process.mode_offset_mm, high, count)


@dataclass
class StatisticalModel:
    names: list[str]
    means: np.ndarray
    covariance: np.ndarray
    samples: np.ndarray | None
    seed: int
    dependence: str

    def evaluate(self, stack, nominal):
        weights = np.array([stack.coefficients.get(name, 0) for name in self.names])
        mean = float(nominal + weights @ self.means)
        contributions = weights * (self.covariance @ weights)
        variance = float(contributions.sum())
        if abs(variance) <= 1e-13 * float(np.abs(contributions).sum()):
            variance = 0.0
        sigma = math.sqrt(max(0.0, variance))
        lower = -math.inf if stack.min_mm is None else stack.min_mm
        upper = math.inf if stack.max_mm is None else stack.max_mm
        report = {
            "dependence": self.dependence,
            "mean_mm": mean,
            "standard_deviation_mm": sigma,
            "variance_contributions_mm2": {
                name: float(contributions[index])
                for index, name in enumerate(self.names)
                if name in stack.coefficients
            },
        }
        if self.samples is None:
            return report | {
                "method": "analytic_normal",
                "central_95_mm": [mean - NORMAL_95 * sigma, mean + NORMAL_95 * sigma],
                "within_limits_fraction": normal_probability(lower, upper, mean, sigma),
            }
        totals = nominal + self.samples @ weights
        size = len(totals)
        hits = int(np.count_nonzero((totals >= lower) & (totals <= upper)))
        return report | {
            "method": "seeded_monte_carlo",
            "central_95_mm": np.quantile(totals, [0.025, 0.975]).tolist(),
            "within_limits_fraction": hits / size,
            "sample_fraction_ci95": wilson(hits, size),
            "samples": size,
            "seed": self.seed,
            "random_generator": "PCG64",
        }


def statistical_model(quantities, config):
    names = [q.id for q in quantities]
    means, sigma = np.array([moments(quantity) for quantity in quantities]).T
    matrix = np.eye(len(names))
    for row in config.correlations:
        i, j = names.index(row.first), names.index(row.second)
        matrix[i, j] = matrix[j, i] = row.rho
    if float(np.linalg.eigvalsh(matrix)[0]) < -1e-12:
        raise ValueError("The declared correlation matrix is not positive semidefinite")
    covariance = matrix * np.outer(sigma, sigma)
    samples = None
    if any(q.process is not None and q.process.distribution != "normal" for q in quantities):
        rng = np.random.Generator(np.random.PCG64(config.seed))
        samples = np.column_stack([sample_offsets(q, rng, config.samples) for q in quantities])
    return StatisticalModel(names, means, covariance, samples, config.seed, config.dependence)
