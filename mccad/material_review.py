"""Advisory manufacturing decisions for one parts list, never a material assignment."""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .design_workflow import store
from .make_guide import Keys, Line, pin, snapshot
from .manufacture import Detail
from .validation import Strict


class Need(Strict):
    property: Literal[
        "strength",
        "stiffness",
        "edge retention",
        "heat",
        "electrical",
        "friction",
        "wear",
        "impact",
        "corrosion",
        "fit",
        "flexibility",
        "hygiene",
        "other",
    ]
    reason: Detail


class Recommendation(Strict):
    items: Keys
    job: Detail
    needs: list[Need] = Field(min_length=1, max_length=4)
    material: Detail
    route: Literal["print", "reuse", "buy", "machine", "cut", "form", "reference", "review"]
    print_use: Literal["candidate", "fit_only", "avoid", "unknown"]
    check: Line

    @model_validator(mode="after")
    def coherent(self):
        if self.route == "print" and self.print_use != "candidate":
            raise ValueError("Choose print only for a candidate for its intended job.")
        return self


def basis(data):
    payload = {**pin(data), "items": data["items"]}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def register(server, request):
    @server.tool()
    def save_material_review(
        material_key: str,
        groups: Annotated[list[Recommendation], Field(min_length=1, max_length=256)],
    ) -> dict[str, object]:
        """Show a Make materials review. Copy material_key and cover every part: ID from manufacturing_parts once. Group only identical needs. Supply short reasons linking job to properties and material. print_use covers typical filament printing for the actual job. Include a concrete check or missing spec. Suggestions only."""
        data = snapshot(request, read_printer=False)
        if basis(data) != material_key:
            raise ValueError("Read manufacturing_parts again. The version, brief or guide changed.")
        ids = [key for group in groups for key in group.items]
        expected = {row["id"] for row in data["items"] if row["id"].startswith("part:")}
        if len(ids) != len(expected) or set(ids) != expected:
            raise ValueError(
                "Cover every modeled part: ID exactly once. Check manufacturing_parts."
            )
        with store(request, write=True) as state:
            guide = state.get("make_guides", {}).get(request.run, {})
            if (
                guide.get("saved_at") != data["saved_at"]
                or state["brief_version"] != data["brief_version"]
                or state.get("review_version") != data["review_version"]
            ):
                raise ValueError("The brief or guide changed. Refresh manufacturing_parts.")
            state.setdefault("material_reviews", {})[request.run] = {
                "key": material_key,
                "groups": [group.model_dump() for group in groups],
            }
            state["version"] += 1
        return {"run": request.run, "count": len(ids)}
