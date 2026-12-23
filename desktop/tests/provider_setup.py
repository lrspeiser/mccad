"""Run the native first-run flow in fresh workspaces. Never copy a login."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

host, app = map(Path, sys.argv[1:3])
verify = "--verify" in sys.argv[3:]
for provider in ("codex", "claude", "gemini"):
    folder = Path(tempfile.mkdtemp(dir=host, prefix=provider + "-"))
    env = {
        k: os.environ[k]
        for k in ("USER", "HOME", "LOGNAME", "LANG", "SHELL", "TMPDIR", "PATH")
        if k in os.environ
    }
    env.update(
        MCCAD_OUT=str(folder / "workspace"),
        OUTPACE_TEST_EXECUTABLE=str(app / "Contents/MacOS/McCAD"),
    )
    if not verify:
        env.update(
            HOME=str(folder),
            CODEX_HOME=str(folder / ".codex"),
            CLAUDE_CONFIG_DIR=str(folder / ".claude"),
            XDG_CONFIG_HOME=str(folder / ".config"),
            XDG_CACHE_HOME=str(folder / ".cache"),
            XDG_DATA_HOME=str(folder / ".local/share"),
            GEMINI_CLI_HOME=str(folder),
            PATH="/usr/bin:/bin:/usr/sbin:/sbin",
        )
        for name in (".codex", ".claude", ".config", ".cache", ".gemini", ".local/share"):
            (folder / name).mkdir(mode=0o700, parents=True)
    else:
        key = "OUTPACE_CLI_" + provider.upper()
        if key in os.environ:
            env[key] = os.environ[key]
    mode = "verify" if verify else "fresh"
    subprocess.run(
        [host / "test", "--setup-test", provider, mode, host / (mode + "-" + provider + ".png")],
        env=env,
        cwd=folder,
        check=True,
        timeout=185,
    )
