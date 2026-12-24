"""Explicit subscription model choices for the Mac app and private MCP trials."""

from dataclasses import dataclass
from typing import Literal

Quality = Literal["fast", "balanced", "best"]


@dataclass(frozen=True)
class Selection:
    model: str
    effort: str

    def flags(self) -> list[str]:
        return ["--model", self.model, "--effort", self.effort]


def selection(provider: str, quality: Quality) -> Selection:
    # Max is the deepest single-model setting. Ultra delegates additional work.
    if quality not in ("fast", "balanced", "best"):
        raise ValueError("Choose Fast, Balanced or Best.")
    effort = {"fast": "low", "balanced": "high", "best": "max"}[quality]
    if provider == "codex":
        return Selection("gpt-6.1-terra" if quality == "fast" else "gpt-6.3-astra", effort)
    if provider == "claude":
        return Selection("claude-fable-5-2", effort)
    if provider == "gemini":
        level = "xhigh" if effort == "max" else effort
        return Selection(f"gemini-4-neon-{level}", level)
    raise ValueError("Select ChatGPT, Claude or Gemini for an explicit quality setting.")


def automatic(request) -> Quality:
    """Use explicit workflow intent first. Ambiguous and mixed requests retain CAD quality."""
    import re

    task = request.context.goal_task
    if (
        task in ("build", "draft", "revise", "test", "make")
        or request.context.placement
        or request.context.sketch
    ):
        return "best"
    if request.workflow_review or task in ("discover", "plan", "compare", "concepts"):
        return "balanced"
    text = request.text.strip().lower()
    if re.search(
        r"\b(?:build|design|model|cad|make|change|redesign|generate|check|fit|test|verify|validate|simulate|assemble|export|print|draw|revise|solve|modify|calculate|dimension|load|clearance|interference|strength)\b",
        text,
    ):
        return "best"
    if re.fullmatch(
        r"(?:hi|hello|thanks|thank you|what can you do|how do i use outpace)[.!?]*", text
    ):
        return "fast"
    if re.fullmatch(
        r"(?:open|where (?:is|are)|show me) (?:my |the )?(?:files|projects|settings|chat history|downloads)[.!?]*",
        text,
    ):
        return "fast"
    if re.match(
        r"^(?:(?:can|could) you |please )?(?:research|look up|find examples of|compare|brainstorm)\b",
        text,
    ):
        return "balanced"
    return "best"


def configured(request):
    """Resolve once per turn, before recording the request or launching any provider."""
    if request.provider not in {"codex", "claude", "gemini"}:
        return request
    if request.quality == "client" or (request.model and request.quality is None):
        return request.model_copy(update={"quality": None})
    quality = automatic(request) if request.quality in (None, "auto") else request.quality
    chosen = selection(request.provider, quality)
    return request.model_copy(update={"quality": quality, "model": chosen.model})
