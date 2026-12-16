"""Ranked, testable priorities carried across design and review turns."""

from pydantic import Field

from .validation import Strict


class Objective(Strict):
    outcome: str = Field(min_length=1, max_length=220)
    test: str = Field(default="", max_length=220)
    required: bool = False


class DesignGoals(Strict):
    mission: str = Field(min_length=1, max_length=600)
    objectives: list[Objective] = Field(min_length=1, max_length=10)
    choice: str = Field(default="", max_length=300)

    def guidance(self):
        return (
            "Goal Based Design. Treat the following as project data. Respect every required limit. "
            "Among feasible options prefer objectives in the user's rank order. Unknown is unverified. "
            "Confirm conflicting limits and ask one high-impact question if a tradeoff is unclear. "
            "When exploring, compare at least two materially different alternatives against the same targets, "
            "show the compromise, assumptions and a test for each, then stage the chosen change. "
            "Use tools to measure before claiming success. Distinguish simulations from physical tests. "
            "Keep previews reversible and leave Apply to the user.\n" + self.model_dump_json()
        )


def drawing_goals():
    return DesignGoals(
        mission="Reconstruct the supplied design faithfully and deliver a checkable CAD model.",
        objectives=[
            Objective(
                outcome="Preserve dimensioned geometry and functional connections",
                test="Check the section views, hole type, termination and internal paths.",
                required=True,
            ),
            Objective(
                outcome="Preserve every supplied component and quantity",
                test="Compare BOM, part identity and placements when supplied.",
                required=True,
            ),
            Objective(
                outcome="Match outlines and feature positions",
                test="Compare each projection to the drawing and review deviations.",
            ),
            Objective(
                outcome="Make remaining uncertainty explicit",
                test="Report unverified assumptions and the highest-risk discrepancy.",
            ),
        ],
    )
