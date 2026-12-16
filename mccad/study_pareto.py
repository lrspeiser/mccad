"""Compare feasible study options on CPU or exact ordinal ranks on Metal."""

from functools import cache

import numpy as np

KERNEL = """
    const uint target = thread_position_in_grid.x;
    const uint count = dimensions[0];
    const uint objectives = dimensions[1];
    if (target >= count) {
        return;
    }
    const uint base = target * objectives;
    for (uint other = 0; other < count; ++other) {
        bool no_worse = true;
        bool better = false;
        for (uint column = 0; column < objectives; ++column) {
            const uint left = ranks[other * objectives + column];
            const uint right = ranks[base + column];
            if (left > right) {
                no_worse = false;
                break;
            }
            better |= left < right;
        }
        if (no_worse && better) {
            on_frontier[target] = 0;
            return;
        }
    }
    on_frontier[target] = 1;
"""


@cache
def metal_runtime():
    try:
        import mlx.core as mx
    except ImportError as error:
        raise ValueError("Metal Pareto search requires the optional Outpace metal runtime") from error
    if not mx.metal.is_available():
        raise ValueError("Metal Pareto search requires an available Metal device")
    kernel = mx.fast.metal_kernel(
        name="mccad_pareto",
        input_names=["ranks", "dimensions"],
        output_names=["on_frontier"],
        source=KERNEL,
    )
    return mx, kernel


def metal_frontier(scores):
    mx, kernel = metal_runtime()
    count, columns = scores.shape
    # Compress each finite CPU score to its exact order. Equal values share a rank,
    # including signed zero. The device only compares integers and preserves every tie.
    ranks = np.empty(scores.shape, dtype=np.uint32)
    for column in range(columns):
        _, ranks[:, column] = np.unique(scores[:, column], return_inverse=True)
    with mx.stream(mx.gpu):
        (frontier,) = kernel(
            inputs=[mx.array(ranks), mx.array([count, columns], dtype=mx.uint32)],
            grid=(count, 1, 1),
            threadgroup=(min(128, count), 1, 1),
            output_shapes=[(count,)],
            output_dtypes=[mx.uint32],
        )
        mx.eval(frontier)
    return np.asarray(frontier).astype(bool)


def cpu_frontier(scores):
    return np.fromiter(
        (
            not (np.all(scores <= row, axis=1) & np.any(scores < row, axis=1)).any()
            for row in scores
        ),
        dtype=bool,
        count=len(scores),
    )
