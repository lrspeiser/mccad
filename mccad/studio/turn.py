"""Run the model in a separate process while the interactive MCP channel stays responsive."""

import os
import subprocess
import sys
import threading

from .session import change, current, folder, run_turns


def start(thread, token):
    app = os.getenv("MCCAD_EXECUTABLE")
    cmd = [app, "--studio-turn"] if app else [sys.executable, "-m", "mccad.studio.turn"]
    with (folder(thread) / "provider.log").open("ab") as log:
        p = subprocess.Popen(
            [*cmd, thread, token],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
            close_fds=True,
        )
    threading.Thread(target=p.wait, daemon=True).start()


def main(thread, token):
    def claim(s):
        turn = current(s, token)
        if not turn.get("waiting_for_worker"):
            raise ValueError("Already running")
        turn.pop("waiting_for_worker")
        turn["worker_pid"] = os.getpid()

    try:
        change(thread, claim)
    except ValueError:
        return
    run_turns(thread, token)


if __name__ == "__main__":
    main(*sys.argv[1:])
