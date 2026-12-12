"""Reproduce the enclosure study. Emits only a JSON summary on stdout.
Build with cargo first. The recorded comparison used ngspice on PATH.
"""

import json
import math
import shutil
from concurrent.futures import ThreadPoolExecutor

from mccad.api import outputs
from mccad.enclosure import Enclosure, Grid
from mccad.packages import materialize
from mccad.revisions import Materialize, Sweep, Write, commit, explore_enclosure


def run():
    project = "example-enclosure"
    initial = commit(Write(project=project, key="base", source={"kind": "enclosure.v1"}))
    shifted = commit(
        Write(
            project=project,
            key="move",
            base=initial["revision"],
            operations=[
                {"op": "parameter.set", "id": "port_x_mm", "value": {"value": 32, "unit": "mm"}}
            ],
        )
    )
    jobs = {"initial": initial, "shifted": shifted}
    nominal = explore_enclosure(Sweep(project=project, revision=shifted["revision"]))
    previous = shifted
    for i, point in enumerate(nominal["front"], 1):
        name = f"nominal-{i}"
        ops = [
            {"op": "parameter.set", "id": k, "value": {"value": v, "unit": "mm"}}
            for k, v in point["dimensions"].items()
        ]
        previous = commit(
            Write(project=project, key=name, base=previous["revision"], operations=ops)
        )
        jobs[name] = previous
    low = commit(
        Write(
            project=project,
            key="less-cooling",
            base=previous["revision"],
            source=Enclosure(port_x_mm=32, film_w_m2k=6.75),
        )
    )
    short = explore_enclosure(Sweep(project=project, revision=low["revision"]))
    tall = Grid(heights_mm=[26, 28, 30, 32])
    expanded = explore_enclosure(Sweep(project=project, revision=low["revision"], grid=tall))
    buffered = commit(
        Write(
            project=project,
            key="one-degree",
            base=low["revision"],
            source=Enclosure(port_x_mm=32, film_w_m2k=6.75, max_surface_c=49),
        )
    )
    margin = explore_enclosure(Sweep(project=project, revision=buffered["revision"], grid=tall))
    previous = buffered
    for name, study, template in [
        ("low-cooling", expanded, low),
        ("one-degree-margin", margin, buffered),
    ]:
        previous = commit(
            Write(
                project=project,
                key="choose-" + name,
                base=previous["revision"],
                source=template["source"] | study["selected"]["dimensions"],
            )
        )
        jobs[name] = previous

    def check(item):
        name, revision = item
        result = materialize(
            Materialize(
                project=project,
                revision=revision["revision"],
                verify_spice=bool(shutil.which("ngspice")),
            )
        )
        root = outputs() / "v2" / result["run"]
        prop = json.loads((root / "properties.json").read_text())
        screen = json.loads((root / "screen.json").read_text())
        if result["interference_count"] or not math.isclose(
            prop["mass_g"], screen["mass_g"], rel_tol=1e-7
        ):
            raise ValueError(f"failed physical checks for {name}")
        return name, {
            key: val for key, val in result.items() if key not in ("handle", "sha256")
        } | {
            "j1_center_x_mm": prop["interfaces"]["connector_center_x_mm"],
            "board_x_mm": revision["source"]["port_x_mm"],
            "step_sha256": result["sha256"]["assembly.step"],
            "pcb_sha256": result["sha256"]["board.kicad_pcb"],
        }

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = dict(pool.map(check, jobs.items()))
    return {
        "nominal": nominal,
        "low_cooling": short,
        "expanded": expanded,
        "one_degree_margin": margin,
        "builds": results,
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, allow_nan=False))
