"""Exercise native dependencies and the bundled Rust feature compiler."""

import json

import cadquery
import mujoco

from .revisions import compile_model


def main():
    graph = {
        "version": "model.v1",
        "unit": "mm",
        "features": {"probe": {"op": "box", "origin": [0, 0, 0], "size": [2, 3, 4]}},
        "parts": {"probe": {"body": "probe", "density_kg_m3": 2700}},
        "occurrences": {"probe": {"part": "probe", "origin": [0, 0, 0]}},
        "frames": {},
    }
    model = compile_model(graph)
    shape = cadquery.Solid.makeBox(2, 3, 4)
    assert shape.isValid() and abs(shape.Volume() - 24) < 1e-9 and model["order"] == ["probe"]
    assert mujoco.MjModel.from_xml_string("<mujoco/>").nbody == 1
    print(
        json.dumps(
            {
                "cadquery": cadquery.__version__,
                "mujoco": mujoco.__version__,
                "volume_mm3": shape.Volume(),
                "compiler": model["compiler"],
            }
        )
    )


if __name__ == "__main__":
    main()
