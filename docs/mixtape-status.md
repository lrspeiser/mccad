# Mixtape engineering task status

[Acceptance report and test campaign](mixtape-qualification.md) · [Machine-readable gate decision](../examples/qualification/results/release-gate.json) · [Original task definitions](mixtape-backlog.md)

The current release decision is **hold**. Software tasks close when the specified check has execution evidence. Physical tasks require observed measurements on the applicable hardware revision. The selected cassette passes the nominal interference checks and the modeled take-up endpoints. The ball path, chassis attachments and real throughput still need qualification.

| Task | Status | Evidence or remaining work |
|---|---|---|
| MC-01 Freeze source fixtures | Done | Both STEP digests are pinned and replayable offline. Three native orthographic references were exported from the published Mixtape assembly and archived locally. |
| MC-02 Isolate X44 flags | Done | Two definitions reproduced the six flags under the original poses. The export adds zero failures. |
| MC-03 Fix new STEP validity failures | Done | Matched local and installed validation found zero new failures. A separate flattened STEP readback agreed. |
| MC-04 Classify inherited failures | Done | OCCT subshape and contextual statuses are recorded for 17 invalid definitions, 31 affected placements and five surface placements. Invalid or non-solid bodies remain ineligible for solid sign-off. |
| MC-05 Verify display fidelity | In progress | Independent GLB readback, sampled surface distances and registered orthographic crops are available. The native print output cropped some geometry, so full-frame mask acceptance remains open. |
| MC-06 Preserve mixed geometry and finishes | Done | The fixture preserves a mixed solid, sheet and curve through STEP edits, along with body and face colors. The scene lists the curve as unmeshed instead of dropping it silently. |
| MC-07 Make re-export safe | Done | Changed source bytes have a different identity. Mapping uses path, geometry, poses, available supplier IDs and neighborhood. A tie requires explicit resolution. |
| MC-08 General assembly editing | Done | Source-specific recipes are unnecessary for general suppression, movement, replacement and insertion. Both fixtures reopened in STEP. |
| MC-09 Expose constraints and preserve hierarchy | In progress | Signed joint and keep-out records and sampled replay are available. Recover and verify all robot joints and transitions. |
| MC-10 Isolate jobs | Done | Isolated import and edit workers, per-digest job deduplication, stage reporting, cooperative cancellation, input limits, timeouts and atomic publication. |
| MC-11 Project access and streaming | Done | Project-scoped authenticated transport, byte-exact resume across file blocks, tamper checks, and signed optional qualification-artifact expiry. |
| MC-12 Measure reuse and CPU/GPU filtering | In progress | Matched exact decisions and measured first and warm filtering, cache sizes and peak RAM for 100 edits on each fixture. Fresh end-to-end parser timing and invalidation cost across model families remain open. |
| MC-13 Resolve wall and support loads | In progress | Both wall pieces are identified. The prototype packet locates hanger positions and calls out missing chassis attachment and retention measurements. |
| MC-14 Finish cassette and handoff | In progress | The 26-solid cassette clears retained geometry at nominal and both ±3 mm take-up limits. The guide reaches the ramp. Select final hardware and measure ball transit, belt tension and tracking. |
| MC-15 Define fill and empty | In progress | Preload-only architecture with a manually lifted stop. The rigid-ball model exercised retention and discharge. Service access and final stop hardware remain open. |
| MC-16 Sweep real robot poses | In progress | 43 turret poses and a wheel-based ground datum. Actual turret zero, hood limits integration, intake, hopper, stop and field sweeps remain open. |
| MC-17 Replace nominal fit with tolerances | In progress | The first cassette position overlaps the ramp by 5.00 mm along the nominal rigid ball line. The corrected 0.4464 mm nominal gap becomes −1.8536 mm under the assumed stack. Obtain physical inputs and redesign to positive margin. |
| MC-18 Finish hardware and service | In progress | Counted cassette STEP and BOM, nominal fastener and bearing callouts and a chassis installation survey template. Grip, edge distance, retention and tool access remain open. |
| MC-19 Characterize game pieces | Blocked on hardware data | No available raw force curves, new/worn specimen dimensions, mass and rebound/rolling data for this evidence set. |
| MC-20 Verify roller pinch points | Blocked on hardware data | Need guarded fixture observations for squeeze, motion, force, slip and damage. |
| MC-21 Calibrate the tray | Blocked on hardware data | 3D model and numeric checks run; fitted parameters and held-out error need observed exit and retention traces. |
| MC-22 Build a continuous contact model | In progress | 3D tray and an exploratory centerline transport model are available. The full-robot foam contact, traction and jam model remains open. |
| MC-23 Verify numerical stability | In progress | The 54 paired tray runs agree at the checked time steps and timing criterion. Full contact and proxy mesh refinement remain open. |
| MC-24 Freeze comparison protocol | Done | Versioned feed, fill, timing, paired holdouts, recovery rule, metrics and decision thresholds are pinned separately from results. |
| MC-25 Measure stock baseline | Blocked on hardware data | Simulated stock controls count both outlets and separate outlets. Need measured runs over the same cases. |
| MC-26 Explore competing mechanisms | Done | Compared stock, passive and active approaches digitally. Screened 216 cassette layouts, checked 18 exact CAD finalists and retained rejected cases. |
| MC-27 Compare paired holdouts | Blocked on hardware data | The held-out proxy ties the stock baseline for active feed. Measured paired trials remain necessary. |
| MC-28 Make failures replayable | In progress | Signed tray trace, source/config hashes, contact IDs, solver penetration and time-step comparison are available through MCP. Full robot jam replay needs calibrated data. |
| MC-29 Check mass and structural response | In progress | Partial stock mass estimates and nominal plate stress, deflection, shank shear and bearing screens. The full CG and inertia, joint strength and fatigue require physical inputs. |
| MC-30 Build a prototype packet | In progress | The review packet contains 26 STEP solids, DXFs, dimension register, a vendor review list and reconciled cassette quantities. Final mounts, hardware, tolerances and load approval remain open. |
| MC-31 Test prototype against stock | Blocked on hardware data | The fabricated unit, guarded bench and measured paired runs are required. |
| MC-32 Gate release and automate replay | Done | The hosted fixture workflow and first private full-size replay passed. The local schedule runs nightly at 2:15 a.m. The gate returns hold and the rollback digest when required evidence is missing. |
