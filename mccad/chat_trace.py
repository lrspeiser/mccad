"""Local timeline for a desktop CAD request, with no prompt or account credentials."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


class ChatTrace:
    def __init__(self, workspace, turn):
        self.id = uuid4().hex
        self.turn = turn
        self.path = Path(workspace) / "desktop" / "traces" / f"{self.id}.jsonl"

    def write(self, event, **fields):
        row = {
            "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "turn": self.turn,
            "event": event,
            **fields,
        }
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with os.fdopen(
                os.open(self.path, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600), "a"
            ) as log:
                log.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            return False
        return True
