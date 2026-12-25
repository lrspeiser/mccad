"""Explicit subscription model choices for the Mac app and private MCP trials."""

from dataclasses import dataclass
from typing import Literal

Quality = Literal[
    "fast", "balanced", "best", "includedMax", "economy", "economy_light", "economy_routine"
]

# Subscription mode keeps the provider's own credentials, MCP tools and project.
# Run local geometry first, then ask the agent for a targeted change.
GUIDANCE = """
Conserve this person's subscription. Use only the context needed for this step.
Read the project summary and relevant pages before requesting larger documents.
Show a small useful editable checkpoint early. Reuse unchanged geometry, evidence
and saved checks on the same revision. Use local Outpace calculations, fit tools
and simulations for repetitive work. Focus on the most consequential unresolved
interface. Make at most one targeted repair per attempt, then show the remaining
issues and suggest a next action. Avoid duplicate tool calls. Never omit a required
check, silently relax a goal or call untested geometry verified to save usage.
"""


def economy_level(request):
    import re

    if request.context.placement or request.context.sketch:
        return "economy"
    if request.context.goal_task in ("make", "discover", "plan", "compare", "concepts"):
        return "economy_routine"
    if request.context.goal_task or request.workflow_review:
        return "economy"
    level = automatic(request)
    if level == "fast":
        return "economy_light"
    text = request.text.lower().strip()
    if re.search(
        r"\b(build|create|design|modify|revise|change|fit|clearance|check|test|simulate|verify|motion|collision|fix|strength|load)\b",
        text,
    ):
        return "economy"
    if level == "balanced" or re.search(
        r"\b(assembly guide|instructions|shopping list|bill of materials|summarize|explain|compare|research)\b",
        text,
    ):
        return "economy_routine"
    return "economy"


def extra_guidance(request):
    return GUIDANCE if (getattr(request, "quality", None) or "").startswith("economy") else ""


@dataclass(frozen=True)
class Selection:
    model: str
    effort: str

    def flags(self) -> list[str]:
        return ["--model", self.model, "--effort", self.effort]


def selection(provider: str, quality: Quality) -> Selection:
    # Max is the deepest single-model setting. Ultra delegates additional work.
    if quality in ("includedMax", "economy", "economy_light", "economy_routine"):
        routine = quality in ("economy_light", "economy_routine")
        effort = {
            "includedMax": "max",
            "economy": "high",
            "economy_light": "low",
            "economy_routine": "medium",
        }[quality]
        if provider == "codex":
            return Selection("gpt-6.2-sol" if routine else "gpt-6.3-astra", effort)
        if provider == "claude":
            return Selection("sonnet" if routine else "opus", effort)
        if provider == "gemini":
            level = "xhigh" if effort == "max" else effort
            return Selection(("gemini-helium-" if routine else "gemini-4-neon-") + level, level)
        raise ValueError("Unknown provider")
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
    if quality in ("economy", "includedMax"):
        if quality == "economy":
            quality = economy_level(request)
        request = request.model_copy(update={"parallel_design": False, "quick_subject": None})
    chosen = selection(request.provider, quality)
    return request.model_copy(update={"quality": quality, "model": chosen.model})


def desktop_selection(request):
    """Resolve the signed-in Claude tier only for Outpace-managed Fable requests."""
    request = configured(request)
    if (
        request.provider == "claude"
        and request.quality in {"fast", "balanced", "best"}
        and request.model == "claude-fable-5-2"
    ):
        from .client_chat import locate
        from .plan_usage import claude_eligible

        if not claude_eligible(locate("claude")):
            quality = {"fast": "economy_light", "balanced": "economy", "best": "includedMax"}[
                request.quality
            ]
            request = request.model_copy(
                update={"quality": quality, "model": selection("claude", quality).model}
            )
    return request
