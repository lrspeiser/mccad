"""Verify a first-launch client using a short-lived, workspace-local challenge."""

import json
import re
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from mcp.server.fastmcp import Context

from .api import outputs
from .codex_chat import signed_in_cli

# Client names reported by initialize. A setup receipt indicates a working
# local tool call, not an identity credential or a grant of permissions.
CLIENTS = {
    "native": {"outpace desktop"},
    "codex": {"codex-mcp-client", "codex", "codex-cli"},
    "claude": {"claude-code", "claude code"},
    "gemini": {"antigravity-client", "antigravity", "antigravity-cli", "gemini-cli"},
}


def pending(code):
    path = outputs() / "desktop" / "connection-request.json"
    try:
        if not re.fullmatch("[a-f0-9]{12}", code) or path.is_symlink():
            raise ValueError
        data = json.loads(path.read_bytes())
        if data["code"] != code or not 0 < data["expires"] - time.time() <= 1801:
            raise ValueError
        return data["client"], data.get("local") is True
    except (OSError, KeyError, ValueError, TypeError):
        raise ValueError("Open Outpace and copy the latest connection check on this Mac.") from None


async def outpace_connect(code: str, ctx: Context) -> dict[str, object]:
    """Complete a pending Outpace setup. Use the short code from Outpace. Never send a provider key."""
    choice, local = pending(code)
    client = ctx.session.client_params.clientInfo.name.lower()
    if client not in CLIENTS.get("native" if local else choice, set()):
        raise ValueError("Use the client selected in Outpace or change your selection there.")
    if choice == "native" or (local and choice == "codex"):
        # Same credential check used by real in-app turns. No inference or key transfer.
        await signed_in_cli()
    elif local:
        from .client_chat import verify_client

        await verify_client(choice)
    if pending(code) != (choice, local):
        raise ValueError("The selected client changed. Try the current connection check.")
    folder = outputs() / "desktop"
    with NamedTemporaryFile(dir=folder, mode="w", delete=False) as out:
        json.dump({"client": choice, "code": code}, out)
    Path(out.name).replace(folder / ("connection-" + code + ".json"))
    return {"connected": True, "client": choice, "message": "Return to Outpace to start designing."}
