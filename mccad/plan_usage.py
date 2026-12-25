"""Local subscription observations. No balances, user IDs, project data or tokens for login."""

import asyncio
import json
import math
import subprocess
import time
from datetime import datetime

from .provider_setup import client_env


def claude_eligible(binary):
    """Fable bills extra on Pro and some organization seats. Unknown means use Opus."""
    try:
        out = subprocess.run(
            [binary, "auth", "status", "--json"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            env=client_env(binary),
            check=True,
            timeout=8,
        )
        d = json.loads(out.stdout)
        return d.get("loggedIn") is True and d.get("subscriptionType") in {"max", "ultra"}
    except (OSError, subprocess.SubprocessError, AttributeError, TypeError, ValueError):
        return False


def subscription_only(quality):
    return quality == "includedMax" or (quality or "").startswith("economy")


def require_subscription(provider, env):
    """A configured API key changes the billing source. Leave that choice to the user."""
    keys = {
        "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI"),
        "claude": (
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_AUTH_TOKEN",
            "ANTHROPIC_BASE_URL",
            "CLAUDE_CODE_USE_BEDROCK",
            "CLAUDE_CODE_USE_VERTEX",
            "CLAUDE_CODE_USE_FOUNDRY",
        ),
    }
    if any(env.get(k, "").lower() not in ("", "0", "false") for k in keys[provider]):
        raise ValueError(
            "An API billing override is active. Use Provider default for API billing or remove the override to use your subscription."
        )


def window(remaining, reset):
    if type(remaining) not in (float, int) or not 0 <= remaining <= 100:
        raise ValueError("Missing usage")
    if isinstance(reset, str):
        reset = datetime.fromisoformat(reset).timestamp()
    return {"left": round(remaining, 2), "reset": int(reset) if reset else None}


def gemini_windows(data):
    return {
        b["window"]: window(b["remaining_fraction"] * 100, b.get("reset_time"))
        for g in data["command"]["data"]["groups"]
        if g["name"] == "Gemini Models"
        for b in g["buckets"]
        if b.get("window") in ("5h", "weekly")
    }


def codex_windows(data):
    rate = (data.get("rateLimitsByLimitId") or {}).get("codex") or data.get("rateLimits") or {}
    return {
        {300: "5h", 10080: "weekly"}[b["windowDurationMins"]]: window(
            100 - b["usedPercent"], b.get("resetsAt")
        )
        for b in (rate.get("primary"), rate.get("secondary"))
        if b and b.get("windowDurationMins") in (300, 10080)
    }


def claude_windows(info):
    limits = info.get("unifiedWindows") or {}
    if info.get("rateLimitType") in ("five_hour", "seven_day") and not limits:
        limits = {info["rateLimitType"]: info}
    return {
        {"five_hour": "5h", "seven_day": "weekly"}[k]: window(
            100 * (1 - b["utilization"]), b.get("resetsAt")
        )
        for k, b in limits.items()
        if k in ("five_hour", "seven_day") and "utilization" in b
    }


def describe(windows, initial):
    if not windows:
        return (
            "Quota unavailable",
            "Check the signed-in provider for remaining usage. Limits and overage settings are personal.",
        )
    labels = []
    details = []
    forecasts = []
    for k in ("5h", "weekly"):
        if k not in windows:
            continue
        row = windows[k]
        name = "5h" if k == "5h" else "Week"
        labels.append(f"{name} {row['left']:g}%")
        if row["reset"]:
            stamp = datetime.fromtimestamp(row["reset"]).strftime("%a %H:%M")
            details.append(f"{name} resets {stamp}.")
            first = initial.get(k)
            if first and first["reset"] == row["reset"]:
                drop = first["left"] - row["left"]
                if drop >= 2:
                    forecasts.append((math.floor(row["left"] / drop), name))
    if forecasts and len(forecasts) == len(windows):
        count, key = min(forecasts)
        details.append(
            f"About {count} similar turns left in the {key.lower()} window at this rate. Shared account activity can change this estimate."
        )
    else:
        details.append("Remaining allowance reported by the provider. Other limits can apply.")
    return " · ".join(labels), " ".join(details)


class PlanMonitor:
    def __init__(self, provider, emit):
        self.provider = provider
        self.emit = emit
        self.initial = None
        self.last = None
        self.steps = {}
        self.step_counts = {}
        self.post({})

    def post(self, windows):
        if self.last == windows:
            return
        if windows and self.initial is None:
            self.initial = windows
        summary, detail = describe(windows, self.initial or {})
        self.emit(
            "plan_usage", provider=self.provider, windows=windows, summary=summary, detail=detail
        )
        self.last = windows

    def check_available(self):
        if any(
            w["left"] == 0 and (not w["reset"] or w["reset"] > time.time())
            for w in (self.last or {}).values()
        ):
            raise ValueError(
                "No included usage remaining. Wait for the indicated reset or choose another connected provider. Your project is saved."
            )

    def codex(self, data):
        try:
            if windows := codex_windows(data):
                self.post(windows)
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
            pass

    async def refresh_codex(self, server):
        try:
            async with asyncio.timeout(5):
                self.codex(await server.call("account/rateLimits/read"))
        except (ValueError, TimeoutError, RuntimeError, OSError):
            pass

    async def refresh_gemini(self, binary):
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                [binary, "usage", "--json"],
                stdin=subprocess.DEVNULL,
                env=client_env(binary),
                capture_output=True,
                check=True,
                timeout=9,
            )
            self.post(gemini_windows(json.loads(result.stdout)))
        except (
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            OverflowError,
            OSError,
            subprocess.SubprocessError,
        ):
            pass

    def client(self, row):
        try:
            if row.get("type") == "rate_limit_event" and (
                windows := claude_windows(row["rate_limit_info"])
            ):
                self.post(windows)
            if self.provider == "claude":
                if row.get("type") == "system" and row.get("subtype") == "init":
                    self.emit("provider_model", model=str(row.get("model", ""))[:80])
                if row.get("type") != "result":
                    return
                usage = row.get("usage", {})
            else:
                if row.get("init"):
                    self.emit("provider_model", model=str(row["init"].get("model", ""))[:80])
                step = row.get("step_update", {})
                if row.get("result"):
                    usage = row["result"].get("usage", {})
                elif step.get("state") == "DONE" and step.get("usage"):
                    key = step["step_index"]
                    current = {
                        k: step["usage"].get(k, 0)
                        for k in (
                            "input_tokens",
                            "output_tokens",
                            "thinking_tokens",
                            "cache_read_tokens",
                        )
                    }
                    if any(type(n) is not int or n < 0 for n in current.values()):
                        return
                    prior = self.steps.get(key, {})
                    self.step_counts = {
                        k: self.step_counts.get(k, 0) + v - prior.get(k, 0)
                        for k, v in current.items()
                    }
                    self.steps[key] = current
                    usage = self.step_counts
                else:
                    return
            if "input_tokens" not in usage or "output_tokens" not in usage:
                return
            hit = usage.get("cache_read_input_tokens", usage.get("cache_read_tokens", 0))
            write = usage.get("cache_creation_input_tokens", 0)
            if any(
                type(v) is not int or v < 0
                for v in (hit, write, usage["input_tokens"], usage["output_tokens"])
            ):
                return
            self.emit(
                "model_usage",
                name="Lead",
                counts={
                    "input": usage["input_tokens"] + hit + write,
                    "cached": hit,
                    "write": write,
                    "output": usage["output_tokens"],
                    "reasoning": usage.get(
                        "thinking_tokens",
                        (usage.get("output_tokens_details") or {}).get("thinking_tokens", 0),
                    ),
                    "peak": 0,
                },
            )
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
            pass
