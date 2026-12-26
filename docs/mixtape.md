# Mixtape · imported assembly and single-turret study

[Watch the 28-second assembly](../examples/milestones/12-mixtape.mp4) · [Open tasks](mixtape-backlog.md) · [CSV](../examples/mixtape/results/backlog.csv) · [MCP request](../examples/mixtape/request.json)

**Review only.** Outpace can render the championship robot and export a modified assembly. Two previously obstructed ball positions fit on a new tray. Usable capacity, automatic loading, full-cycle flow, reliable discharge and manufacturability are open questions. Preserve the stock robot for comparison.

![Team 971 original and Outpace single-turret study from the same camera](../examples/mixtape/results/comparison.png)

## Which machine

The double turret identifies Team 971’s 2026 Mixtape. The [team archive](https://www.spartanrobotics.org/cad) points to the [public Onshape document](https://frc971.onshape.com/documents/cabaa0c1c77517916df80783/w/48cb057db38a03cc202ff44e/e/96844befd4591dac162d657b?aa=true). See the [team release](https://www.chiefdelphi.com/t/971-spartan-robotics-cad-and-code-release-2026/521651) and [technical report](https://drive.google.com/file/d/1PfhJofQEu_8XKpQQXGB4PS9FT03UiCHQ/view?usp=sharing), especially the hopper and indexer on pages 11–12. The moving intake, powered separator and rollers matter when comparing flow. Team 971 designed the original machine. The single-turret alternative is an Outpace study.

I used the visible geometry in **971 Final Championship Robot**, exported as STEP AP242 with Z up and no preprocessing. The exact input is 113,566,915 bytes with SHA-256 `b84943ea2ab40927f759cea914361e7311c412dcc257de2fee8204ab2021cb51`. The source and full derived CAD stay local. A new export can differ even when the design looks unchanged. Do not change the digest to force a match.

## What the test found in 0.12

The [0.13 STEP investigation](step-readback.md) checks the same geometry in the same poses on both sides of the round trip. It shows that the six additional flags below were already present before export in the original installed poses.

The earlier small parametric design workflow and fixed vendor import could not ingest this robot as a general assembly. Release 0.12 adds an OpenCascade XDE reader, per-definition cache, instance transforms, tessellation, GLB, validity reports and signed artifact retrieval. The example is a specific edit recipe. There is no general constraint solver for an arbitrary STEP import. The robot’s design history, joint limits and drive behavior do not come along with the solids.

| Check | Observed result | Evidence |
| --- | --- | --- |
| Original import | 11 top groups, 2,110 placements, 788 distinct body records, 8,600,458 placed triangles | [Source audit](../examples/mixtape/results/source-check.json) |
| Original validity | 31 invalid placements from 17 definitions. One non-solid record. 213 definitions use a fallback finish. | [Source audit](../examples/mixtape/results/source-check.json) |
| Independent GLB decode | Trimesh reopened all 2,110 original and 1,495 modified placements. Largest axis-aligned bounds difference across both files was 0.0693 mm. | [Scene readback](../examples/mixtape/results/glb-check.json) |
| Derived BREP | 1,495 solids, 21 inherited invalid placements, zero additional failures. Maximum bounds difference about 0.0000001 mm. | [Native readback](../examples/mixtape/results/brep-check.json) |
| Derived STEP | 1,495 solids, maximum bounds difference 0.000074 mm. All 20 additions passed. 21 inherited and 6 additional invalid placements remain. | [STEP readback](../examples/mixtape/results/reopened.json) |

The six new STEP failures map to Kraken X44 instances of definitions `42_0` and `373_0`. The check uses greedy one-to-one matching of bounds. Equal bounds can hide swapped identities or shape changes. The BREP preserves the solid compound, while the STEP writer groups parts at the top level and saves deeper paths in JSON. Renders use the exact source placements and tessellated additions. They use sampled colors and illustrative lighting. A pixel comparison with native Onshape, complete topology equivalence and full material fidelity remain open.

## Mechanical changes

- Keep the positive-X turret group `1.6` and ramp `1.4`. Suppress the opposite turret `1.9`, ramp `1.8`, two-way separator `1.11.31` and selected drive and ring hardware under `1.5`. The [change list](../examples/mixtape/results/changes.json) names 634 removed placements and one edited wall. Verify the shared support hardware by inspection.
- Keep 1,475 placements. Cut the original folded wall to form a discharge opening. The cut leaves a separate return that needs retention. Add a tray, two side walls, back wall, removable stop, bridge and webs. Add a transverse belt, drums, shafts, supports and a motor envelope. The new group contains 20 solids including the two pieces of wall.
- The 170 × 393 mm floor has an 18% grade (10.2°). Two [nominal 5.91 in FUEL balls](https://andymark.com/products/official-rebuilt-fuel) fit at centers 159.52 mm apart. Model coordinates are millimetres. The highest ball reaches Z 556.54 mm relative to the CAD origin. Verify the ground datum, overhead limits and moving intake. There is no automatic route up to the tray yet.
- Eighteen candidate solid intersections survived the bounding-box filter. None exceeded 0.0001 mm³. The screen skips original wall contacts with retained parts and unrelated retained pairs. It does not validate fasteners, service access, shaft support, loading, moving poses or tolerance stacks.
- A proposed cross-feed centerline overlapped the ramp by 14.53 mm. Shifting the belt axis from Y −100 to −84 mm and revising the centerline to Y 15.057 and Z 173.1 mm left 0.4464 mm to the closest rigid part, excluding intended belt contact. This is too little evidence for a fabrication release. The idler axis ends at X 82 and the remaining ramp is at X 209.55. Positive transport across that distance is unverified.
- The [continuous centerline check](../examples/mixtape/results/flow.json) connects tray exit to hopper, cross-feed and ramp. Along those proposed waypoints, the handoff requires up to 8.11 mm of nominal overlap with a roller. The existing under-roller and ramp-entry probes require 9.89 and 10.14 mm. The rigid test fails. Measure actual ball and roller compliance and verify whether the powered surfaces can make the ball follow this route.

## Why the grade changed

The [MuJoCo sweep](../examples/mixtape/results/slope-comparison.json) exercised five grades, three sliding coefficients, three rolling friction parameters and two gate states. Each trial starts two 215 g rigid balls from rest. Exit means both centers passed the lip. All 45 trials with the gate present kept both centers behind the lip for 1.8 s. The gate was present or absent for the entire trial. There was no simulated opening mechanism.

| Grade | Both crossed by 1.8 s with gate absent | Slowest successful pair | Top of loaded ball, CAD Z |
| --- | ---: | ---: | ---: |
| 11% | 6/9 | 1.246 s | 536.26 mm |
| 14% | 6/9 | 1.335 s | 544.91 mm |
| 16% | 9/9 | 1.741 s | 550.71 mm |
| **18%** | **9/9** | **1.349 s** | **556.54 mm** |
| 21% | 9/9 | 1.071 s | 565.34 mm |

I chose the lowest tested grade that cleared every open case within 1.5 s. This exploratory cutoff trades discharge time against height. Only the 18% tray was committed to CAD. The simulation includes a tilted floor, two spheres, gravity and an optional stop. It omits side impacts, crowding, foam deformation, the conveyor and the rest of the robot. The friction combinations are assumptions. These runs do not measure jam rate or throughput. The next comparison must count balls through both original outlets and through the one remaining outlet under equal inputs.

## Run through Outpace

A trusted operator installs a local file. The API takes its digest. Budget several minutes and multiple gigabytes for the first import. The original run staged the XDE transfer, body audit, export and verification separately, then registered the results with the same publication function. Use the following commands for a clean replay in the repo.

```sh
uv run --locked --extra motion python -m mccad.imports --install "/path/to/original.step"
# Use this digest only with the exact source above.
src=b84943ea2ab40927f759cea914361e7311c412dcc257de2fee8204ab2021cb51
uv run --locked --extra motion python -m mccad.imports --derive "$src"
uv run --locked --extra motion python -m mccad.mcp
```

Call `assembly_review` with the [example arguments](../examples/mixtape/request.json). For any installed STEP, set `source` to the printed SHA-256 and `variant` to `source`. The optional `prefix` filters occurrence IDs, for example `1.6.` or `added-`. Use `offset` and `limit` to page. The authenticated HTTP equivalent is `POST /v2/assembly` with the inner request object. The result includes status, summary, instances, artifact hashes and a signed handle. Use `artifact_read` with the handle, file name, byte offset and limit. There is no remote path argument. The pinned `mixtape-single` request can trigger a first build. Precompute with the motion extra to include the friction study and XML models and avoid long client waits.

```sh
# On the server host, after both variants are available
uv run --locked --extra motion python -m examples.mixtape_runs out/mixtape
uv run --locked --with trimesh==5.2.5 python -m examples.check_mixtape out/mixtape
```

The first command checks both stdio responses, reads the start and end of each STEP and GLB via MCP, and copies the full artifacts locally with SHA verification. The second produces independent GLB readback and native BREP checks. The two large STEP files, native compound, scenes, 20 individual part files, reports and simulation XML stay on the host. [Reproduce the film](milestones.md#12--mixtape) using the same geometry. See the [six-day plan](mixtape-backlog.md) before attempting a hardware build.
