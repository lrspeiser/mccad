"""Compile legacy carrier parameters into editable model.v1 primitives."""

from .study import STOCK, Section


def carrier_model(part: Section, span_mm: float):
    """Migrate the bare carrier. The populated-board load stays in the carrier case."""
    features = {}
    body = None
    for i, (y, z, width, height) in enumerate(part.rectangles()):
        node = f"rail_{i}"
        features[node] = {
            "op": "box",
            "origin": [0, y - width / 2, z - height / 2],
            "size": [span_mm, width, height],
        }
        if body is None:
            body = node
        else:
            joined = f"union_{i}"
            features[joined] = {"op": "fuse", "left": body, "right": node}
            body = joined
    return {
        "version": "model.v1",
        "unit": "mm",
        "features": features,
        "parts": {
            "carrier": {"body": body, "density_kg_m3": STOCK[part.material]["density_kg_m3"]}
        },
        "occurrences": {"beam": {"part": "carrier", "origin": [0, 0, 0]}},
    }
