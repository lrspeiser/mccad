"""Read both registered assemblies through stdio, checking full bytes on the server host."""

import asyncio
import base64
import os
import shutil
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mccad.api import outputs
from mccad.mixtape_pin import SOURCE
from mccad.packages import sha


async def run(dest):
    dest.mkdir(parents=True, exist_ok=True)
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(name, req):
            response = await client.call_tool(name, {"request": req})
            if response.isError:
                raise ValueError(response.content)
            return response.structuredContent

        for variant in ["source", "mixtape-single"]:
            r = await call("assembly_review", {"source": SOURCE, "variant": variant, "limit": 1})
            root = outputs() / "v2" / r["handle"].split(".")[0]
            for name, digest in r["sha256"].items():
                src = root / name
                if name in ["original.step", "single.step", "original.glb", "single.glb"]:
                    for offset in (0, src.stat().st_size - 512):
                        part = await call(
                            "artifact_read",
                            {"handle": r["handle"], "name": name, "offset": offset, "limit": 512},
                        )
                        with src.open("rb") as f:
                            f.seek(offset)
                            assert f.read(512) == base64.b64decode(part["base64"])
                        assert part["sha256"] == digest
                shutil.copyfile(src, dest / name)
                if sha(dest / name) != digest:
                    raise ValueError("digest mismatch")
            shutil.copyfile(root / "manifest.json", dest / (variant + "-manifest.json"))
            print(variant, r["matches"], len(r["sha256"]), r["status"])


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("out/mixtape")))
