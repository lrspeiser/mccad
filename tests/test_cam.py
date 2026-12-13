import asyncio
import json
import re
from hashlib import sha256
from zipfile import ZipFile

import pytest

from examples.cam_fixture import MACHINE, REVIEWER, replay, setup
from mccad.assembly_edit import ExportCAD, export_cad
from mccad.cam import cam_post, setup_plan, simulate_cam
from mccad.cam_inputs import CamSetup, PostCAM, SimulateCAM
from mccad.imports import install
from mccad.packages import sha
from mccad.revisions import sign


def test_exact_cam_output_is_bound_to_reviewed_motion(tmp_path, monkeypatch):
    trace = asyncio.run(replay(tmp_path))
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))

    def handle(bundle):
        run = bundle["run"]
        return run + "." + sign(run + ":" + sha(tmp_path / "v2" / run / "manifest.json"))

    passed = trace["passed"]
    approved = trace["posted"]
    assert passed["report"]["uncut_upper_mm3"] < 1e-4 and passed["report"]["gouge_upper_mm3"] < 1e-4
    assert passed["report"]["fixture_clearance_lower_bound_mm"] >= 0.2
    with ZipFile(tmp_path / "cam-fixture.zip") as archive:
        program = archive.read("program.ngc")
        strings = program.decode("ascii").splitlines()
        assert sha256(program).hexdigest() == approved["program_sha256"]
        receipt = json.loads(archive.read("cam-approval.json"))
        plan = json.loads(archive.read("cam-setup.json"))
        simulated = json.loads(archive.read("cam-path.json"))["moves"]
        position = plan["start_mm"]
        # Decode the posted linear blocks independently of the post generator.
        blocks = [line for line in strings if re.match(r"^G[01] [XYZ]", line)]
        assert len(blocks) == len(simulated) == 49
        for line, move in zip(blocks, simulated, strict=True):
            words = {key: float(value) for key, value in re.findall(r"([XYZF])(-?[0-9.]+)", line)}
            assert position == move["from_mm"]
            position = [words.get(axis, value) for axis, value in zip("XYZ", position, strict=True)]
            assert position == move["to_mm"]
            if move["mode"] == "rapid":
                assert line.startswith("G0 ") and "F" not in words
            else:
                feed = plan["plunge_mm_min"] if move["mode"] == "plunge" else plan["feed_mm_min"]
                assert line.startswith("G1 ") and words["F"] == feed
        assert position == plan["start_mm"]
        assert "G43 H1" in strings
        assert any("#5400" in line for line in strings)
        assert strings[-1] == "M30"

    proof = PostCAM(simulation=handle(passed), reviewer=REVIEWER, signature=receipt["signature"])
    with pytest.raises(ValueError, match="passing signed"):
        cam_post(proof.model_copy(update={"simulation": handle(trace["blocked"])}))
    with pytest.raises(ValueError, match="signature"):
        cam_post(proof.model_copy(update={"signature": "0" * 128}))
    assert cam_post(proof)["run"] == approved["run"]

    plan = setup(approved["source"]["revision"])
    near_stop = {"id": "near_stop", "min_mm": [24, 14, 0], "max_mm": [24.9, 19, 8]}
    close = setup_plan(CamSetup.model_validate(plan | {"fixtures": [*plan["fixtures"], near_stop]}))
    missed_clearance = simulate_cam(SimulateCAM(setup=close["handle"]))
    assert missed_clearance["challenge"] is None
    assert any(
        issue["code"] == "TOOL_FIXTURE_CLEARANCE" for issue in missed_clearance["report"]["issues"]
    )

    short_machine = plan["machine"] | {
        "travel": {"min_mm": [-20, -20, -180], "max_mm": [80, 150, 0]}
    }
    travel = simulate_cam(
        SimulateCAM(
            setup=setup_plan(CamSetup.model_validate(plan | {"machine": short_machine}))["handle"]
        )
    )
    assert travel["challenge"] is None
    assert any(issue["code"] == "AXIS_TRAVEL_EXCEEDED" for issue in travel["report"]["issues"])

    runout = setup_plan(
        CamSetup.model_validate(plan | {"tool": plan["tool"] | {"runout_mm": 0.003}})
    )
    uncertain = simulate_cam(SimulateCAM(setup=runout["handle"]))
    assert uncertain["challenge"] is None
    assert uncertain["report"]["runout_mm"] == 0.003
    assert uncertain["report"]["uncut_upper_mm3"] > plan["max_residual_mm3"]
    assert uncertain["report"]["gouge_upper_mm3"] > plan["max_gouge_mm3"]

    imported = install(tmp_path / "v2" / passed["run"] / "cam-target.step")
    exchange = export_cad(ExportCAD(source=imported))
    target = setup_plan(
        CamSetup.model_validate(
            plan
            | {
                "source": {"kind": "exchange", "handle": exchange["handle"]},
                "part": exchange["items"][0]["id"],
            }
        )
    )
    assert target["source"]["kind"] == "exchange"
    assert target["target"]["volume_mm3"] == pytest.approx(passed["report"]["target_volume_mm3"])

    config = tmp_path / "cam-reviewers.json"
    reviewers = json.loads(config.read_text())
    reviewers[REVIEWER]["machines"] = ["another-mill"]
    config.write_text(json.dumps(reviewers))
    with pytest.raises(ValueError, match="machine approval scope"):
        cam_post(proof)
    reviewers[REVIEWER]["machines"] = [MACHINE]
    config.write_text(json.dumps(reviewers))
    (tmp_path / "v2" / passed["run"] / "cam-target.step").write_bytes(b"changed")
    with pytest.raises(ValueError, match="missing or changed"):
        cam_post(proof)
