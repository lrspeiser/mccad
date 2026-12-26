# Simulate and review a mill program

Outpace can stage a metric three-axis job for one solid, generate flat-end cutter paths, and check the stock and workholding before posting a LinuxCNC program. The setup, simulated moves and machine program share the same signed CAD pin.

[Watch the fixture CAM replay](../examples/milestones/43-cam-fixture.mp4) · [Download the STEP, setup, simulation and signed example post](../examples/cam-fixture.zip)

## Stage and check a setup

1. Call `cam_setup_plan` with the project, native part revision or checked STEP occurrence, and part-local translation into the setup frame. Declare stock and workholding boxes, the metric machine travel and G54 origin, the measuring position for the loaded tool, the tool geometry, feeds and spindle limits, and the intended cuts. The current profile supports a plunge bore cut at cutter diameter and a rounded rectangular pocket with a perimeter and raster. The pocket corner radius is the nominal cutter radius.
2. Call `cam_simulate` with the setup handle. The worker checks the target against stock and sweeps the physical tool envelopes through each linear move. It checks nominal remaining stock on cutter rapids, upper-bound stock against the shank and holder, fixture clearance with the declared radial runout, and each commanded axis endpoint. It compares the predicted remaining stock against the target solid and records residual material and gouge bounds using the declared runout range. The simulation returns a signed path, stock STEP, issue report and viewer model.
3. Use `viewer_open` to inspect the stock and workholding, and `issue_list` to identify the specific move and fixture behind a collision. For a passing simulation, inspect the setup and review the signature challenge. The challenge pins the machine, selected part, setup manifest, canonical path, simulation report and program SHA-256.
4. A reviewer signs the challenge with an Ed25519 key authorized for that project and machine in `cam-reviewers.json`. Call `cam_post` with the simulation handle, reviewer ID and signature. The service rechecks the signed files, validates the signature, regenerates the program and matches its digest before publishing `program.ngc`, the setup, analysis, and receipt. Machine movement is outside the service.

The reviewer file maps reviewer IDs to `public_key` (the raw 32-byte Ed25519 public key in hex), `projects` and `machines`. The replay signs the canonical bytes produced by `approval_message(challenge, reviewer, [])` using its own example key.

The HTTP routes are `POST /v2/cam/setup`, `/v2/cam/simulate` and `/v2/cam/post`. Private team editors can stage and simulate a setup. Posting requires the matching team approver and a machine-scoped CAM reviewer key.

## Profile and verification

The post emits a metric LinuxCNC program with exact-stop motion, G54 and the declared tool length compensation. Before spindle start it checks the loaded tool, tool-table diameter, active offsets, G54 rotation and reviewed start position. The machine input records travel in machine coordinates and G54 before tool length compensation. [LinuxCNC parameters and offsets](https://linuxcnc.org/docs/stable/html/gcode/overview.html) · [LinuxCNC tool length compensation](https://linuxcnc.org/docs/stable/html/gcode/tool-compensation.html)

The first profile models rigid stock and tools, box workholding, center-cutting plunges, and axis-aligned moves. Forces, grip, deflection, controller configuration, spindle interlocks and physical clearances need machining qualification. The published example uses a demonstration machine and key. A physical machine run remains a separate acceptance step. The example additionally checks its final stock STEP in Gmsh and tests the posted linear blocks against every approved move.

## Replay

```sh
uv run --extra fea python -m examples.cam_fixture /tmp/mccad-cam
```

The fixture starts with an 80 × 50 × 10 mm blank, a rounded recess and two through bores. A temporary stop blocks the recess plunge at move 3. With the stop removed, the 49-move simulation matches the STEP target within the declared residual and gouge budgets. The example signs and publishes that exact program.
