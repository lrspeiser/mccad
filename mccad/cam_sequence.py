"""A sequence of indexed three-axis setups on one immutable part."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .cad_evidence import pin_cad
from .cam_inputs import CamSetup
from .cam_path import program_moves
from .packages import publish_files, save
from .validation import Strict


class IndexedSetup(CamSetup):
    orientation: Literal["top", "bottom", "left", "right", "front", "back"] = Field(
        description="Face up. Top is +Z, bottom -Z, left -X, right +X, front -Y, back +Y. Rotate about part origin, then translate by part_offset_mm."
    )


class CamSequence(Strict):
    setups: list[IndexedSetup] = Field(min_length=2, max_length=6)

    @property
    def project(self):
        return self.setups[0].project

    @property
    def source(self):
        return self.setups[0].source

    @model_validator(mode="after")
    def identity(self):
        ref = self.setups[0]
        for item in self.setups:
            if (item.project, item.source, item.part, item.stock.material) != (
                ref.project,
                ref.source,
                ref.part,
                ref.stock.material,
            ):
                raise ValueError("Every setup must share the same source, part and stock material")
            program_moves(item)
        return self


def simulate_sequence(request: CamSequence) -> dict[str, object]:
    """Simulate two to six indexed setups, carrying exact remaining stock and runout bounds between orientations. Check re-clamping, machine travel, tool, holder, residual and gouge. Review only. No machine program is posted."""
    return simulate_pinned(request, pin_cad(request.source))


def simulate_pinned(request, cad, native_build=None):
    first = request.setups[0]
    if first.part not in cad.parts:
        raise ValueError("Choose a part in this revision")
    base = outputs() / "v2"
    base.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=base) as temp:
        root = Path(temp)
        save(root, "sequence-input.json", request.model_dump(mode="json"))
        # Remove source capabilities and intermediate build artifacts before publishing.
        with TemporaryDirectory(dir=root) as stage:
            if native_build is None:
                cad.stage(Path(stage), viewer=False)
            else:
                # Use exactly the part STEP measured by this revision review.
                name = f"part-{first.part}.step"
                (Path(stage) / name).write_bytes((native_build / name).read_bytes())
            worker("indexed_geometry", root, Path(stage).name, timeout_s=420)
        (root / "sequence-input.json").unlink()
        report = json.loads((root / "cam-sequence.json").read_text())
        report["source"] = cad.pin
        save(root, "cam-sequence.json", report)
        return publish_files(
            root,
            {
                "status": "cam_sequence",
                "project": first.project,
                "source": cad.pin,
                "part": first.part,
                "report": report,
            },
        )
