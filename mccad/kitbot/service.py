"""MCP and local HTTP entry point. No provider calls or arbitrary filesystem access."""

from typing import Literal

from pydantic import Field

from ..validation import Strict
from .trials import DATA, prompt, score, search


class KitBotTrial(Strict):
    case: Literal["intake", "battery", "drive"]
    action: Literal["brief", "check", "solve"] = "brief"
    proposal: dict[str, object] | None = Field(default=None, max_length=20)


def kitbot_trial(request: KitBotTrial) -> dict[str, object]:
    """Get a frozen KitBot brief, check a dimension proposal, or solve the measured grid locally."""
    case = request.case
    if request.action == "brief":
        return {
            "prompt": prompt(case),
            "source": DATA["kit"],
            "donor": DATA["donor"] if case == "intake" else None,
        }
    if request.action == "solve":
        return search(case)
    try:
        return score(case, request.proposal or {})
    except (KeyError, TypeError, OverflowError, ValueError) as e:
        raise ValueError("Supply numeric fields from the KitBot brief on the stated grid") from e
