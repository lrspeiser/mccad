import asyncio
import os
import sys

import pytest

from mccad.kitbot.__main__ import compare, write_report
from mccad.kitbot.cad import build
from mccad.kitbot.providers import record_manual
from mccad.kitbot.trials import CANDIDATES, DATA, prompt, score, search


def test_recordings(tmp_path):
    report = compare(tmp_path, sample=True)
    for case, row in report.items():
        assert row["gpt"]["optimal"]
        assert row["gpt"]["prompt_sha256"] == row["claude"]["prompt_sha256"]
        assert row["claude"]["passed"] == (case != "battery")
        assert row["gpt"]["seconds"] > 0 and row["claude"]["seconds"] > 0
    assert report["battery"]["claude"]["metrics"][3] == "-27.44 mm below pack"
    assert report["intake"]["mccad"]["examined"] == 16632
    assert DATA["counts"] == [621, 369, 284]
    assert DATA["conflicts"]["0"][0] > 0
    write_report(tmp_path, report)
    assert "__PAYLOAD__" not in (tmp_path / "index.html").read_text()


def test_reject_invalid_and_non_clear():
    case = "intake"
    p = search(case)["proposal"]
    assert not score(case, p | {"z": 75, "gap": -1.24})["passed"]
    assert not score(case, p | {"i": 7})["passed"]
    with pytest.raises(ValueError):
        score(case, p | {"x": float("inf")})
    p = search("battery")["proposal"]
    for bad in [{"lift": 188}, {"remove": [19]}, {"y": 0}, {"retained": 0}, {"large": 6.5}]:
        assert not score("battery", p | bad)["passed"]
    p = search("drive")["proposal"]
    for bad in [{"small": 16, "output": 48}, {"consistent": 1}, {"torquePct": 100}]:
        assert not score("drive", p | bad)["passed"]


def test_record(tmp_path):
    record_manual(tmp_path, "drive", "claude", "web", 2, "{“why”:“</script>”}")
    report = compare(tmp_path)
    assert not report["drive"]["claude"]["passed"] and "gpt" not in report["drive"]
    write_report(tmp_path, report)
    assert (tmp_path / "index.html").read_text().count("</script>") == 1
    with pytest.raises(FileExistsError):
        record_manual(tmp_path, "drive", "claude", "web", 2, "{}")


@pytest.mark.parametrize("case", CANDIDATES)
def test_concepts(case, tmp_path):
    item = build(case, search(case)["proposal"], tmp_path)
    assert item["solids"] == (1 if case == "battery" else 2)
    assert (tmp_path / item["file"]).exists()


def test_kitbot_stdio(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def check():
        argv = [sys.executable, "-m", "mccad.mcp"]
        if os.getenv("KITBOT_APP"):
            argv = [os.environ["KITBOT_APP"], "--mcp"]
        params = StdioServerParameters(
            command=argv[0], args=argv[1:], env={**os.environ, "MCCAD_OUT": str(tmp_path)}
        )
        report = compare(tmp_path, True)
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            for case, row in report.items():

                async def query(case=case, **body):
                    response = await client.call_tool(
                        "kitbot_trial", {"request": {"case": case, **body}}
                    )
                    assert not response.isError
                    return response.structuredContent

                assert (await query())["prompt"] == prompt(case)
                assert (await query(action="solve"))["proposal"] == row["mccad"]["proposal"]
                for k in ["gpt", "claude"]:
                    actual = await query(action="check", proposal=row[k]["proposal"])
                    assert actual["checks"] == row[k]["checks"]

    asyncio.run(check())


def test_reopen_floor_interference(tmp_path):
    from mccad.kitbot.cad import drop_check

    report = compare(tmp_path, True)["battery"]
    for vendor, expected in [("gpt", 20.562), ("claude", -27.438)]:
        result = drop_check(report[vendor]["proposal"], tmp_path / vendor)
        assert result["signed_gap_mm"] == expected
        assert (result["overlap_mm3"] > 0) == (expected < 0)
