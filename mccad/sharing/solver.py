"""Fixed numerical recipes only. Never run scripts or accept local paths from peers."""

import json
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from ..revisions import Read, Write, load, proposed_record
from ..study import Study
from ..validation import Strict


class Sweep(Strict):
    feature: str = Field(pattern="^[a-z][a-z0-9_]{0,47}$")
    dimension: str = Field(pattern="^[a-z][a-z0-9_]{0,47}$")
    values_mm: list[float] = Field(min_length=2, max_length=24)

    @model_validator(mode="after")
    def check(self):
        if len(set(self.values_mm)) != len(self.values_mm) or not all(
            0 < v <= 5000 for v in self.values_mm
        ):
            raise ValueError("Choose distinct positive millimeter values")
        return self


class Recipe(Strict):
    kind: Literal["carrier.v1", "sketch_mass.v1"]
    study: Study | None = None
    sweep: Sweep | None = None

    @model_validator(mode="after")
    def check(self):
        if self.kind == "sketch_mass.v1":
            if not self.sweep or self.study is not None:
                raise ValueError("Choose a sketch and test dimensions")
        elif self.sweep is not None:
            raise ValueError("Use a carrier study")
        return self


def carrier(study, index, total):
    import numpy as np

    from .. import study as s

    parts = list(s.enumerate_parts(study))[index::total]
    if not parts:
        return {"evaluated": 0, "feasible": 0, "best": None}
    values = s.evaluate(np, np.array([s.inputs(p) for p in parts], dtype=np.float64), study)
    study_hash = s.digest(
        [study.model_dump(), s.STOCK, s.BOARD, s.DIVIDERS, s.VIN, s.LOAD_OHM, s.TOL, s.G]
    )
    rows = []
    for part, v in zip(parts, values.tolist(), strict=True):
        metrics = dict(zip(s.METRICS, v, strict=True))
        if not s.failures(study, metrics):
            spec = asdict(part)
            rows.append(
                {
                    "id": s.digest([study_hash, spec])[:24],
                    "part": spec,
                    "metrics": metrics,
                    "failed": [],
                }
            )
    return {
        "evaluated": len(parts),
        "feasible": len(rows),
        "best": s.frontier(rows)[0] if rows else None,
    }


def native(parent, sweep, index, total):
    from ..solids import evaluate

    if parent["source"].get("kind") != "custom.v1" or len(parent["plan"]["order"]) > 128:
        raise ValueError("Choose a small native design with a driving sketch dimension")
    rows = []
    for v in sweep.values_mm[index::total]:
        try:
            command = Write(
                project=parent["project"],
                key="grotto-sweep",
                base=parent["revision"],
                operations=[
                    {
                        "op": "sketch.dimension",
                        "id": sweep.feature,
                        "dimension": sweep.dimension,
                        "value": {"value": v, "unit": "mm"},
                    }
                ],
            )
            plan = proposed_record(command, parent)["plan"]
            graph = plan["model"]
            shapes = evaluate(graph["features"], plan["order"], plan.get("sketch_points"))
            mass = 0.0
            for occurrence in graph["occurrences"].values():
                part = graph["parts"][occurrence["part"]]
                solid = shapes[part["body"]]
                if not solid.isValid() or solid.Volume() <= 0:
                    raise ValueError("Invalid solid")
                mass += solid.Volume() * part["density_kg_m3"] / 1e6
            rows.append({"mm": v, "mass_g": round(mass, 6)})
        except (ValueError, RuntimeError, ArithmeticError, KeyError):
            rows.append({"mm": v, "invalid": True})
    return {"evaluated": len(rows), "rows": rows}


def execute(recipe, project, revision, index, total):
    if recipe.kind == "carrier.v1":
        return carrier(recipe.study or Study(), index, total)
    from tempfile import TemporaryDirectory

    from ..api import worker

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "task.json").write_text(
            json.dumps([project, revision, recipe.sweep.model_dump(), index, total])
        )
        worker("sharing.solver", root, timeout_s=90)
        return json.loads((root / "result.json").read_bytes())


def merge(recipe, results):
    from ..study import enumerate_parts, frontier

    count = sum(r["evaluated"] for r in results)
    if recipe.kind == "carrier.v1":
        if count != sum(1 for _ in enumerate_parts(recipe.study or Study())):
            raise ValueError("Incomplete study")
        ranked = frontier([r["best"] for r in results if r["best"]])
        return {
            "evaluated": count,
            "feasible": sum(r["feasible"] for r in results),
            "selected": ranked[0] if ranked else None,
        }
    rows = sorted([row for r in results for row in r["rows"]], key=lambda row: row["mm"])
    if [r["mm"] for r in rows] != sorted(recipe.sweep.values_mm):
        raise ValueError("Incomplete sweep")
    return {
        "evaluated": count,
        "rows": rows,
        "lightest": min(
            (r for r in rows if "mass_g" in r), key=lambda r: r["mass_g"], default=None
        ),
        "limits": "Calculated mass only. Verify fit, loads and manufacturability separately.",
    }


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1])
    project, revision, sweep, index, total = json.loads((root / "task.json").read_bytes())
    parent = load(Read(project=project, revision=revision))
    data = native(parent, Sweep.model_validate(sweep), index, total)
    (root / "result.json").write_text(json.dumps(data, allow_nan=False))
