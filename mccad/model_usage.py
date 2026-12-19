"""Per-turn model counts. Do not infer subscription charges from API prices."""

KEYS = {
    "input": "inputTokens",
    "cached": "cachedInputTokens",
    "write": "cacheWriteInputTokens",
    "output": "outputTokens",
    "reasoning": "reasoningOutputTokens",
}


def counts(data):
    return {name: max(0, int(data.get(key) or 0)) for name, key in KEYS.items()}


class TurnUsage:
    """Codex sends cumulative thread counters, including repeated notifications."""

    def __init__(self, fresh=False):
        self.start = counts({}) if fresh else None
        self.peak = 0

    def update(self, usage):
        total, last = counts(usage["total"]), counts(usage["last"])
        if not total["input"] and not total["output"]:
            return None
        if self.start is None:
            self.start = {key: max(0, total[key] - last[key]) for key in total}
        self.peak = max(self.peak, last["input"])
        return {key: max(0, total[key] - self.start[key]) for key in total} | {"peak": self.peak}
