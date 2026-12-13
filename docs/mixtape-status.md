# Mixtape engineering task status

[Review without robot access](mixtape-remote-review.md) · [Digital checks and milestone film](mixtape-digital.md) · [Acceptance report and test campaign](mixtape-qualification.md) · [Machine-readable gate decision](../examples/qualification/results/release-gate.json) · [Original task definitions](mixtape-backlog.md)

**18 of 32 tasks are complete.** Eight tasks have digital evidence with open hardware-dependent work. Six are blocked on hardware data.

The current release decision is **hold**. Software tasks close when the specified check has execution evidence. Physical tasks require observed measurements on the applicable hardware revision. The selected cassette passes the nominal interference checks and the modeled take-up endpoints. The ball path, chassis attachments and real throughput still need qualification.

| Task | Status | Evidence or remaining work |
|---|---|---|
| MC-01 Freeze source fixtures | Done | Both STEP digests are pinned and replayable offline. Three native orthographic references were exported from the published Mixtape assembly and archived locally. |
| MC-02 Isolate X44 flags | Done | Two definitions reproduced the six flags under the original poses. The export adds zero failures. |
| MC-03 Fix new STEP validity failures | Done | Matched local and installed validation found zero new failures. A separate flattened STEP readback agreed. |
| MC-04 Classify inherited failures | Done | OCCT subshape and contextual statuses are recorded for 17 invalid definitions, 31 affected placements and five surface placements. Invalid or non-solid bodies remain ineligible for solid sign-off. |
| MC-05 Verify display fidelity | Done | Three complete registered Onshape comparisons reached 98.1%, 94.6% and 95.7% silhouette IoU. Independent GLB placement, fallback materials and surface samples are recorded. |
| MC-06 Preserve mixed geometry and finishes | Done | The fixture preserves a mixed solid, sheet and curve through STEP edits, along with body and face colors. The scene lists the curve as unmeshed instead of dropping it silently. |
| MC-07 Make re-export safe | Done | Changed source bytes have a different identity. Mapping uses path, geometry, poses, available supplier IDs and neighborhood. A tie requires explicit resolution. |
| MC-08 General assembly editing | Done | Source-specific recipes are unnecessary for general suppression, movement, replacement and insertion. Both fixtures reopened in STEP. |
| MC-09 Expose constraints and preserve hierarchy | Done | Nested STEP names and placements are verified. Both fixtures replay explicit joints and keep-outs, including a continuous sweep between sampled endpoints. Physical calibration stays in MC-16. |
| MC-10 Isolate jobs | Done | Isolated import and edit workers, per-digest job deduplication, stage reporting, cooperative cancellation, input limits, timeouts and atomic publication. |
| MC-11 Project access and streaming | Done | Project-scoped authenticated transport, byte-exact resume across file blocks, tamper checks, and signed optional qualification-artifact expiry. |
| MC-12 Measure reuse and CPU/GPU filtering | Done | Both fixtures have cold, warm and header-rebuild timing, peak RAM and cache sizes. CPU and Metal matched the exact results on 100 edits per fixture. |
| MC-13 Resolve wall and support loads | In progress | Both wall pieces and the digital load path are documented. The chassis attachment and window return retention still need measured offsets and a load check. |
| MC-14 Finish cassette and handoff | In progress | All 26 solids fit at nominal and both take-up bounds. The 897.37 mm nominal belt path and guide are documented. Hardware selection, tension, tracking and the contested ball transfer remain open. |
| MC-15 Define fill and empty | In progress | The tray is preload-only, with a manually lifted gate. Retention and discharge have digital replays. Final gate hardware, recovery access and physical retention remain open. |
| MC-16 Sweep real robot poses | In progress | The two stock turrets have continuous screens at documented commanded limits and the fixture exercises a slider. Actual zero, hard stops, intake, hopper, loaded gate, and field checks remain open. |
| MC-17 Replace nominal fit with tolerances | In progress | The fixed-roller layout remains −1.854 mm after the assumed stack. A CAD sweep found 55 routes with modeled reserve. Every one introduced a lower roller-to-hub overlap. Repackage the drive interface and recheck the route. |
| MC-18 Finish hardware and service | In progress | Nominal bearing and shaft dimensions, DXFs and parts count are recorded. The 4.5 mm hanger through-hole leaves 0.75 mm side ligament. Grip, retention, tool access and edge strength remain open. |
| MC-19 Characterize game pieces | Blocked on hardware data | No available raw force curves, new/worn specimen dimensions, mass and rebound/rolling data for this evidence set. |
| MC-20 Verify roller pinch points | Blocked on hardware data | Need guarded fixture observations for squeeze, motion, force, slip and damage. |
| MC-21 Calibrate the tray | Blocked on hardware data | 3D model and numeric checks run; fitted parameters and held-out error need observed exit and retention traces. |
| MC-22 Build a continuous contact model | Done | 3D stock and cassette contact trials record every ball, contact IDs, solver penetration, jams and loss. Physical calibration and useful throughput prediction depend on MC-19, MC-20, MC-21 and MC-25. |
| MC-23 Verify numerical stability | Done | 117 runs independently refined the timestep and roller facets. 26 of 39 cases met the joint criterion. All 13 sensitive cases stay flagged, with source occurrence references. |
| MC-24 Freeze comparison protocol | Done | Versioned feed, fill, timing, paired holdouts, recovery rule, metrics and decision thresholds are pinned separately from results. |
| MC-25 Measure stock baseline | Blocked on hardware data | Simulated stock controls count both outlets and separate outlets. Need measured runs over the same cases. |
| MC-26 Explore competing mechanisms | Done | Compared stock, passive and active approaches digitally. Screened 216 cassette layouts, checked 18 exact CAD finalists and retained rejected cases. |
| MC-27 Compare paired holdouts | Blocked on hardware data | The held-out proxy ties the stock baseline for active feed. Measured paired trials remain necessary. |
| MC-28 Make failures replayable | Done | Reproduced the largest numerical overlap and the largest stable jam through MCP and HTTP. Trace bytes verified against signed hashes, with case, model and contact IDs. |
| MC-29 Check mass and structural response | In progress | BOM-reconciled CAD inertia and CG are available for 1.565 kg of known cassette stock. Full robot mass properties, joint loads, fatigue, impact and pullout need the hardware inputs. |
| MC-30 Build a prototype packet | In progress | Reopened and reconciled 26 assembly solids, individual STEP files and four DXFs. The 1,515-occurrence integrated STEP reopened with zero new invalid bodies. The review packet includes stock sizes, belt and drilling callouts, vendor candidates and reference envelopes. Final fastener schedule and fit tolerances need hardware data. |
| MC-31 Test prototype against stock | Blocked on hardware data | The fabricated unit, guarded bench and measured paired runs are required. |
| MC-32 Gate release and automate replay | Done | The hosted fixture workflow and first private full-size replay passed. The local schedule runs nightly at 2:15 a.m. The gate returns hold and the rollback digest when required evidence is missing. |
