import asyncio
import json
import os
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent
TEXT = "Build the CAD shown in the attached drawing. Preserve all dimensions, holes, and features. If parts are supplied, place all instances unchanged according to the drawing and BOM. Check the result, fix mistakes, and save your best complete answer."


async def run(src, dest, arm):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", str(ROOT / "trial.py"), str(src), str(dest)],
        env={"PYTHONPATH": os.environ["PYTHONPATH"]},
    )
    async with stdio_client(params) as (r, w), ClientSession(r, w) as client:
        await client.initialize()
        t = time.monotonic()
        result = await client.call_tool("cad_chat", {"text": TEXT, "workflow": arm})
        if result.isError:
            raise ValueError(str(result.content)[:700])
        payload = result.structuredContent or json.loads(result.content[0].text)
        (dest / "chat.json").write_text(
            json.dumps({"seconds": time.monotonic() - t, "text": TEXT, "result": payload}, indent=2)
        )
        print(src.name, arm, str(payload)[:300], flush=True)


async def main():
    src, dest = map(Path, sys.argv[1:3])
    sem = asyncio.Semaphore(int(os.environ.get("PAIRS", "3")))

    async def pair(case):
        async with sem:
            print("begin", case, flush=True)
            await asyncio.gather(
                *(
                    run((src / case).resolve(), (dest / case / arm).resolve(), arm)
                    for arm in ["stock", "outpace"]
                    if not (dest / case / arm).exists()
                )
            )

    results = await asyncio.gather(*(pair(n) for n in sys.argv[3:]), return_exceptions=True)
    for r in results:
        if isinstance(r, Exception):
            raise r


if __name__ == "__main__":
    asyncio.run(main())
