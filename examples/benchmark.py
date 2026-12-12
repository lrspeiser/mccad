"""Warm arithmetic benchmark on Apple Silicon. Run as a module, with the metal extra."""

import json
import statistics
import time
from importlib.metadata import version

import mlx.core as mx
import numpy as np

from mccad.study import Study, enumerate_parts, evaluate, inputs


def compare(count):
    s = Study()
    designs = np.array([inputs(p) for p in enumerate_parts(s)])
    data = np.tile(designs, (count, 1))
    load = np.repeat(np.linspace(s.upset_g, 1, count), len(designs))
    floats = data.astype(np.float32)
    load32 = load.astype(np.float32)

    def metal():
        with mx.stream(mx.gpu):
            result = evaluate(mx, mx.array(floats), s, load_g=mx.array(load32))
            mx.eval(result)
            return np.asarray(result)

    def cpu64():
        return evaluate(np, data, s, load_g=load)

    def cpu32():
        return evaluate(np, floats, s, load_g=load32)

    fns = [cpu64, cpu32, metal]
    times = {fn.__name__: [] for fn in fns}
    baseline = cpu64()
    err = float(np.max(np.abs(metal() / baseline - 1)))
    if not np.isfinite(err) or err > 2e-5:
        raise ArithmeticError("outside parity target")
    for fn in fns:
        fn()
    for _ in range(15):
        fns = fns[1:] + fns[:1]
        for fn in fns:
            tick = time.perf_counter_ns()
            result = fn()
            elapsed = (time.perf_counter_ns() - tick) / 1e6
            times[fn.__name__].append(elapsed)
            del result
    return {
        "designs": len(designs),
        "loads": count,
        "rows": len(data),
        "median_ms": {k: statistics.median(v) for k, v in times.items()},
        "metal_max_relative_error": err,
    }


if __name__ == "__main__":
    if not mx.metal.is_available():
        raise RuntimeError("requires Apple Silicon with Metal")
    print(
        json.dumps(
            {
                "device": mx.device_info()["device_name"],
                "numpy": np.__version__,
                "mlx": version("mlx"),
                "trials": 15,
                "batches": [compare(i) for i in [1, 16, 256]],
            },
            indent=2,
        )
    )
