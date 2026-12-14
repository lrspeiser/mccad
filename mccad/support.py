"""Size a uniform, ideally clamped beam. Recheck each finalist from its actual STEP file."""

import json
from dataclasses import asdict
from typing import Literal

from pydantic import Field, field_validator

from .api import worker
from .carrier import carrier_model
from .packages import save, sha
from .requirements import Candidate, Check, Requirement
from .revisions import Custom
from .study import STOCK, G, Section, bending, sections


class Support(Requirement):
    kind: Literal["support_load.v1"]
    span_mm: float = Field(ge=60, le=400)
    end_load_n: float = Field(gt=0, le=100, description="Total end load including payload inertia")
    acceleration_g: float = Field(
        default=1, ge=1, le=30, description="Downward acceleration on beam mass"
    )
    max_tip_mm: float = Field(gt=0, le=10)
    min_yield_ratio: float = Field(default=2, ge=1, le=20)
    max_width_mm: float = Field(default=30, gt=0, le=500)
    max_depth_mm: float = Field(default=12, gt=0, le=500)

    objectives = ("mass_g", "predicted_tip_mm")
    architecture_key = "family"
    limitations = (
        "Ideal full-face clamp and traction. Payload, clamp and fasteners are external.",
        "Synthetic material properties. Yield check covers nominal bending stress only.",
        "No local buckling, joint, fatigue, vibration or impact assessment.",
    )

    @field_validator("span_mm")
    @classmethod
    def grid(cls, span):
        if round(span, 3) != span:
            raise ValueError("span must lie on the 1 um grid")
        return span

    def candidates(self):
        for part in sections(
            ("plate", "tee", "channel", "box"),
            (18, 22, 26, 30),
            (6, 8, 10, 12),
            (1, 1.5, 2, 2.5),
            STOCK,
        ):
            area, z, inertia = part.section()
            mat = STOCK[part.material]
            mass, tip, stress = bending(
                area,
                max(-z, part.depth_mm + z),
                inertia,
                mat["density_kg_m3"],
                mat["young_mpa"],
                self.span_mm,
                self.acceleration_g * G / 1000,
                self.end_load_n,
            )
            params = asdict(part)
            yield Candidate(
                params,
                [
                    Check("width_mm", part.width_mm, self.max_width_mm),
                    Check("depth_mm", part.depth_mm, self.max_depth_mm),
                    Check("mass_g", mass, self.max_mass_g),
                    Check("predicted_tip_mm", tip, self.max_tip_mm),
                    Check(
                        "nominal_yield_ratio", mat["yield_mpa"] / stress, self.min_yield_ratio, True
                    ),
                ],
                (mass, tip),
            )

    def source(self, trial):
        return Custom(
            kind="custom.v1",
            graph=carrier_model(Section(**trial.parameters), self.span_mm),
        )

    def verify(self, root, trial, built):
        part = Section(**trial.parameters)
        step = root / "part-carrier.step"
        # The existing standalone replay tool consumes carrier.step.
        (root / "carrier.step").write_bytes(step.read_bytes())
        save(
            root,
            "case.json",
            {
                "schema_version": "cantilever.v1",
                "step_sha256": sha(step),
                "span_mm": self.span_mm,
                "volume_mm3": part.section()[0] * self.span_mm,
                "material": STOCK[part.material],
                "end_load_n": self.end_load_n,
                "acceleration_m_s2": self.acceleration_g * G,
                "support": "clamp x=0",
                "load": "traction x=span and body force, both toward -Z",
            },
        )
        coarse, fine = [json.loads(worker("fea", root, size)) for size in ("6", "4")]
        change = abs(coarse["tip_mm"] / fine["tip_mm"] - 1)
        save(root, "fea.json", {"coarse": coarse, "fine": fine, "relative_mesh_change": change})
        return [
            Check("mesh_change_fraction", change, 0.02),
            Check("fine_tip_mm", fine["tip_mm"], self.max_tip_mm),
            Check("coarse_tip_mm", coarse["tip_mm"], self.max_tip_mm),
        ]
