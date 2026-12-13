"""Reproduce the worst stable contact case through the same APIs agents use."""

import argparse
import asyncio
import base64
import json
import os
import sys
from hashlib import sha256
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from starlette.testclient import TestClient

from examples.digital_joint_checks import requests
from mccad.http import app
from mccad.packages import save


def extract(response):
    if response.isError or not response.structuredContent:
        raise RuntimeError(f"MCP call failed: {response.content}")
    return response.structuredContent


async def replay(study):
    worst = max(study["trials"], key=lambda row: row["runs"][0]["max_solver_overlap_mm"])
    stable = next(row for row in study["trials"] if row["case_sha256"] == study["replay_id"])
    return {
        "largest_overlap": await verified_replay(study["source"], worst),
        "largest_stable_jam": await verified_replay(study["source"], stable),
    }


async def verified_replay(source, expected):
    trial = expected["trial"]
    request = {
        "source": source,
        "seed": trial["seed"],
        "case": "transport",
        "transport": trial,
    }
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
    )
    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()
        motion = extract(
            await client.call_tool("assembly_sweep", {"request": requests()["fixture"]})
        )
        result = extract(await client.call_tool("qualification_replay", {"request": request}))
        summary = result["summary"]
        assert summary["model_sha256"] == expected["runs"][0]["model_sha256"]
        assert summary["case_sha256"] == expected["case_sha256"]
        assert summary["final"] == expected["runs"][0]["final"]
        assert summary["stability"] == expected["combined"]
        artifacts = {}
        for name in ("trace.json", "model.xml", "contact-geometry.json", "stability.json"):
            args = {"handle": result["handle"], "name": name}
            output = bytearray()
            while True:
                data = extract(await client.call_tool("artifact_read", {"request": args}))
                output.extend(base64.b64decode(data["base64"], validate=True))
                if data["next_offset"] is None:
                    break
                args["offset"] = data["next_offset"]
            assert sha256(output).hexdigest() == result["sha256"][name]
            artifacts[name] = result["sha256"][name]
    secret = "local-digital-endpoint-check"
    os.environ["MCCAD_TOKEN"] = secret
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {secret}"}
        http_motion = client.post("/v2/assembly/sweep", json=requests()["fixture"], headers=headers)
        http_replay = client.post("/v2/qualification/replay", json=request, headers=headers)
        assert http_motion.status_code == http_replay.status_code == 200
        assert http_motion.json()["sha256"] == motion["sha256"]
        assert http_replay.json()["sha256"] == result["sha256"]
    return {
        "request": request,
        "scope": "Uncalibrated contact study. The overlap is a solver signal.",
        "mcp_tools": ["assembly_sweep", "qualification_replay", "artifact_read"],
        "http_routes": ["/v2/assembly/sweep", "/v2/qualification/replay"],
        "api_and_mcp_report_hashes_equal": True,
        "verified_artifact_sha256": artifacts,
        "case": summary,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("study", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    result = asyncio.run(replay(json.loads(args.study.read_text())))
    save(args.output.parent, args.output.name, result)
