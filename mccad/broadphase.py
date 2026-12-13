"""Deterministic, conservative AABB screening on CPU or Apple Metal."""

import numpy as np


def candidates(probes, parts, backend="cpu"):
    """AABB filtering is conservative. Contact and near-boundary pairs go to exact CAD."""
    if backend == "metal":
        import mlx.core as mx

        if not mx.metal.is_available():
            raise RuntimeError("Metal is not available")
        probe = mx.array(probes, dtype=mx.float32)
        part = mx.array(parts, dtype=mx.float32)
        # Float32 rounds both endpoints. Pad by a scale-dependent value
        # larger than their combined rounding error before any rejection.
        scale = mx.maximum(
            mx.maximum(
                mx.max(mx.abs(probe), axis=-1)[:, None], mx.max(mx.abs(part), axis=-1)[None, :]
            ),
            1.0,
        )
        pad = (4 * np.finfo(np.float32).eps * scale)[..., None]
        mask = mx.all(
            (probe[:, None, :3] <= part[None, :, 3:] + pad)
            & (part[None, :, :3] <= probe[:, None, 3:] + pad),
            axis=-1,
        )
        mx.eval(mask)
        return np.asarray(mask)
    if backend != "cpu":
        raise ValueError("backend must be cpu or metal")
    probe = np.asarray(probes, dtype=float)
    part = np.asarray(parts, dtype=float)
    return np.all(
        (probe[:, None, :3] <= part[None, :, 3:]) & (part[None, :, :3] <= probe[:, None, 3:]),
        axis=-1,
    )
