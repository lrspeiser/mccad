# Mixtape engineering acceptance

[21-second milestone video](../examples/milestones/15-mixtape-qualification.mp4) · [32-task status](mixtape-status.md) · [Frozen protocol](../examples/qualification/protocol.json)

The release decision is **hold**. McCAD generated and reopened a 26-solid cassette and checked the nominal position and both ±3 mm take-up limits. The plate first intersected the retained ramp. Shorter plates clear it, and wider take-up slots clear the carriers at both ends of travel. The first cassette position cleared the robot hardware, but the rigid ball overlapped the retained ramp by 5.00 mm. Moving the cassette 6 mm restores 0.446 mm of nominal clearance to the valid tested parts. The current tolerance stack still gives a negative margin. The proposed tray is for manual preload. Automatic loading and driven discharge through every stage remain open.

## Source and evidence

- Mixtape uses the privately retained Team 971 AP242 export with the pinned digest. On a fresh 0.13 import it contains 2,114 placements, including four detached shells absent from the older cache. The new audit identifies 31 invalid placements and five non-solid placements. These shapes remain identifiable for review and are excluded from solid mass and exact collision sign-off. [Source](mixtape.md) · [Geometry audit](../examples/qualification/results/mixtape-geometry-audit.json)
- Team 971 documents roughly 210 degrees of mechanical turret travel and a 50-degree hood range. The published right-turret controller uses −90° to +95°. The CAD axis comes from the positive-X bearing. The 43-pose bounds sweep spans ±105° around the imported reference and uses the installed hood angle. The nominal wheel solids establish a −44.45 mm ground datum. The highest modeled ball is 600.99 mm above that plane. Controller zero, intake and hopper motion require more evidence. [Team report](https://drive.google.com/file/d/1PfhJofQEu_8XKpQQXGB4PS9FT03UiCHQ/view?usp=sharing) · [Controller source](https://github.com/frc971/971-second-robot-2026/blob/c3bedc14824b415637ba21402fa3ab8afb8ff547/src/main/java/frc/robot/subsystems/superstructure/TurretRight.java) · [Sweep](../examples/qualification/results/mixtape-turret-sweep.json)
- Searches of the public repository and the accessible robotics Drive returned source code, design documentation, and practice or task records. They did not locate raw FUEL load curves, guarded roller fixture measurements or paired discharge logs for Mixtape. [Team repository](https://github.com/frc971/971-second-robot-2026) · [Official FUEL](https://andymark.com/products/official-rebuilt-fuel)
- CPU and Metal produced equal exact decisions on 100 edits each for Mixtape and the non-robot fixture. Mixtape returned 213 intersections and 10 unresolved pairs. The fixture returned 111 intersections and no unresolved pairs. Warm Metal filtering cut Mixtape’s broad-phase time from 4.42 ms to 1.21 ms on this Mac. Exact checks took approximately 11.7 seconds. These are measurements from this run. [Mixtape results](../examples/qualification/results/mixtape-broadphase.json) · [Fixture results](../examples/qualification/results/fixture-broadphase.json)

Native Onshape exports were compared with three orthographic McCAD renders. The visible-crop registration can reveal rendering discrepancies. Visible-crop mask overlap measured 92.1% front, 97.6% right and 97.2% top. Full-frame acceptance remains open because the native print export clipped the silhouette. A separate OCCT check compared sampled triangle centers with the exact BREP surfaces. [Mask comparison](../examples/qualification/results/native-mask-comparison.png) · [Surface samples](../examples/qualification/results/mixtape-display-samples.json)

The [hosted fixture workflow](https://github.com/lrspeiser/mccad/actions/runs/49079933166) passed. The private full-size regression is scheduled locally for 2:15 a.m. The first replay reopened 1,499 placements and 1,495 solids without adding local or installed validity failures. [Private replay summary](../examples/qualification/results/private-regression-pass.json)

## Mechanical review packet

The prototype is a **cassette for review**. The packet includes the standalone STEP, 26 individual STEP parts, four DXF profiles, a stock list, motion envelopes, a dimension register and a vendor review list. The evidence includes the 216-layout search, 18 exact finalists, rejected shapes and intersections, the two take-up endpoints, and a mass estimate with unresolved bought-part masses.

The nominal sealed bearing envelope is 10 × 19 × 5 mm. NSK's 6800DD is a catalog candidate. Belt backing, the installed tension range, the exact motor flange and shaft collars need part selection and verification. [NSK catalog](https://www.nsk.com/engineering/6800dd-dgbb-sr.html)

| Interface | Evidence and needed work |
| --- | --- |
| Cut wall and return | The original window cut leaves two solids. Keep both pieces in the reference so each can receive a chassis attachment. The chassis survey must establish the attachment points. |
| Tray and stop | The current tray is preload only. It stores two nominal balls. Retention and opening were explored in the model. Verify retention and service access on the physical fixture. |
| Drive and free travel | The belt reaches the idler axis at X 100 mm. The support guide extends to X 209.55 mm. The geometry provides support, while motion across the unpowered region requires a measured roller and ball test. |
| Fit and wear | The previous rigid line had 0.4464 mm nominal clearance. The preliminary tolerance stack totals 2.30 mm, leaving −1.8536 mm. Measure the tolerances and verify a revised path. |
| Strength | A simply supported strip screen estimates deflection, nominal shank shear and bearing stress. Whole-robot mass and center of gravity, chassis joints, pullout and fatigue remain unresolved. |

## Simulation and comparison

The 3D tray model adds side walls, an actuated stop, off-center starts and a simulated abrupt stop. Across 54 modeled cases, the 1.0 ms and 0.5 ms runs agreed on discharge and loss states and stayed within 50 ms of each other on exit timing for pairs of balls that exited. The ball and contact parameters are uncalibrated. The trace retains first contact IDs and worst modeled penetration. Use qualification_replay through MCP or POST /v2/qualification/replay to reproduce a case and fetch the XML and trace.

The stock and alternative centerline models are exploratory transport screens. On the frozen seed set the stock model delivers 180 balls split between both outlets. The active alternative delivers 180 through one outlet. The passive alternative delivers 178. The idealized active case ties stock. The models leave out foam response, actual roller traction, hopper crowding, hardware variability and the real recovery reversal. Physical throughput and jam comparisons remain open.

## Test campaign

Use the [unfilled measurement templates](../examples/qualification/measurements) to capture raw evidence. Conduct physical testing at Team 971’s approved bench using their fixture and guarding procedures. Record the robot revision, fixture revision, instrumentation, operator, video or logger reference, seed, ball IDs and calibrated units.

1. Characterize new and worn pieces separately. Label each specimen and reserve held-out balls before fitting parameters. Capture three orthogonal diameters, mass, rolling threshold on the installed contact surface, rebound height and loading and unloading force curves.
2. Capture guarded roller trials at the existing handoff and ramp nips. Record commanded and measured speed, squeeze, first entry, slip, exit time, force and observed damage. Include data through unloading to distinguish compression from damage.
3. Run the same fill, retention and discharge protocol on stock and candidate robots. Count both original outlets separately and together. Preserve the exact timestamped state for accepted, retained, delivered, lost and jammed balls. Record reversal, wear, loose supports and interference. Keep held-out runs out of calibration.
4. Link physical evidence to the SHA-256 hashes of the source, candidate CAD and frozen protocol. Place reviewed evidence records and their raw files in the project's qualifications directory under the design SHA-256. The gate checks file bytes and requires measured evidence for physical requirements.

## Run the software

```sh
uv run --locked --all-extras python -m mccad.mcp
uv run --locked --all-extras python -m examples.qualification_simulation out/mixtape-sim
uv run --locked python -m examples.qualification_geometry "$CACHE" out/mixtape-geometry-audit.json
uv run --locked python -m examples.qualification_mechanical "$CACHE" out/mixtape-cassette
```

Assembly matching compares installed digests and proposes mappings. Ambiguous twins stay unresolved. Assembly layout publishes explicitly supplied joint limits and keep-outs beside the STEP. The job endpoints support deduplicated submission, status and cancellation. The qualification gate returns blockers and a rollback digest. MCP and HTTP operation names are in the [API contract](openapi.json).

Operators can isolate HTTP projects with the MCCAD_PROJECTS environment variable, a JSON mapping of project names to bearer tokens. Project files live below the projects directory of MCCAD_OUT. Stdio sessions use the output path supplied by their launcher.
