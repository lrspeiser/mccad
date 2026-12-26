# Outpace work plan for imported machines

See the [current 32-task status](mixtape-status.md) and [acceptance evidence](mixtape-qualification.md). This page preserves the original task definitions.

[Benchmark and measured results](mixtape.md) · [Download the task list](../examples/mixtape/results/backlog.csv)

Continue with MC-01, MC-04 and MC-19. The first decisions are whether a round trip can preserve the original bodies and how much roller compression real game pieces tolerate. Keep the championship assembly as the control. Defer electronics.

These are 32 proposed tasks in six workdays of focus, totaling about 152 person-hours. Roles and estimates assume parallel work and exclude parts lead time. Carry unfinished dependencies forward. Physical qualification may take substantially longer. P0 blocks the relevant claim or release. P1 broadens coverage or improves speed. Dependencies take precedence over priority. Completed items below link to the 0.13 evidence. The effort total reflects the original scope and estimates.

**Decision rule.** Claim extra usable capacity only when more balls can enter, survive motion and be delivered. Claim better flow only when the frozen comparison shows improvement on the selected metric with acceptable throughput, reliability and damage. Until then label the change a geometry study. Retain the two-turret control and preserve evidence for failed candidates.

## Day 1 · Establish geometry we can trust

- [x] **MC-01 · Freeze two source fixtures**<br>
  P0 · Exchange · 3 h<br>
  Archive the exact AP242 privately with its digest, export settings and a native reference view. Add a small shareable non-FRC machine with repeated instances, surfaces and mirrored placement. Both replay offline.

- [x] **MC-02 · Isolate the six X44 regressions**<br>
  P0 · Exchange · 5 h · after MC-01<br>
  Reduce definitions 42_0 and 373_0 to independent test cases. Compare validity flags, tolerance, edge counts and volume before export, in BREP and after STEP. File minimal reproductions.

- [x] **MC-03 · Eliminate newly invalid STEP geometry**<br>
  P0 · Kernel · 6 h · after MC-02<br>
  Try alternate writer settings and preservation of the unmodified component. Reopen in two readers. No new local or installed validity failures across the full export. [Readback evidence](step-readback.md). Document inherited flags for MC-04.

- [x] **MC-04 · Classify inherited geometry failures**<br>
  P0 · Kernel · 4 h · after MC-01<br>
  Report exact OCCT error and affected faces for 17 original definitions, 31 placements and the non-solid. Record repair, replace or explicit exclusion. Block collision and mass sign-off on affected bodies.

- [x] **MC-05 · Verify display fidelity independently**<br>
  P0 · QA · 4 h · after MC-01<br>
  Compare front, side and top masks against native views with intake and turrets in identical poses. Compare per-part transforms and sampled surface distances. List missing geometry and each fallback material with a review image.

- [x] **MC-06 · Preserve mixed surfaces and finishes**<br>
  P1 · Exchange · 4 h · after MC-01<br>
  Test a compound containing a solid, sheet and wire, a transparent cover and a multi-color face set. Preserve all supported geometry and materials. Emit a warning for every dropped item.

## Day 2 · Turn the one-off change into a reusable API

- [x] **MC-07 · Make re-export safe**<br>
  P0 · Platform · 5 h · after MC-01<br>
  Match by supplier ID, source path, geometry signature and neighborhood. Test reordered instances and changed headers. Detect ambiguous twins and stop for mapping. Never replay ordinal selectors on a different digest.

- [x] **MC-08 · Implement general assembly edits**<br>
  P0 · Platform · 6 h · after MC-07<br>
  Add typed select, suppress, replace, insert and transform operations with preview, dependency checks and rollback. Repeat on the non-FRC fixture without Mixtape logic. Verify a non-robot example and the full robot. Reject invalid handles and missing explicitly required parts. [Editor and fixture](assembly-edit.md).

- [x] **MC-09 · Preserve hierarchy and expose constraints**<br>
  P1 · Exchange · 5 h · after MC-08<br>
  Reopen nested exports and compare instance names and world transforms. Store explicit joints and keep-outs separately. Flag inferred mates and unsupported source features. Replay moves on both fixtures.

- [x] **MC-10 · Isolate heavy imports and derivations**<br>
  P0 · Platform · 5 h · after MC-01<br>
  Use bounded worker processes, per-digest locks, timeouts, progress, cancellation and atomic publish. Duplicate concurrent calls build once. Malformed or oversized inputs leave the service responsive and no partial assets.

- [x] **MC-11 · Harden access and streaming**<br>
  P1 · Platform · 4 h · after MC-10<br>
  Check project authorization for installed assemblies and signed reads. Test tampering, expiry policy, tenant isolation, interrupted transfer and byte-exact resume. Run through HTTP and stdio.

- [x] **MC-12 · Measure reuse at scale**<br>
  P1 · Performance · 5 h · after MC-10<br>
  Record cold and warm wall time, peak RAM, cache size and invalidations for both fixtures. Compare CPU and GPU candidate filtering on 100 edits. Confirm identical exact interference decisions with no missed pairs.

## Day 3 · Make the single-turret design mechanically complete

- [ ] **MC-13 · Resolve the cut wall and support loads**<br>
  P0 · Mechanical · 5 h · after MC-04<br>
  Locate both pieces left by the window cut. Retain the return or replace it with a continuous formed part. Show an attachment and load path for every new part, including the belt motor and stop.

- [ ] **MC-14 · Finish the belt mechanism**<br>
  P0 · Mechanical · 5 h · after MC-13<br>
  Model bearings, shaft retention, tension range, drive connection, tracking, guards and replaceable belt. Dimension transfer from the idler at X 82 to the ramp at X 209.55. Show positive support or measured free travel across the gap.

- [ ] **MC-15 · Define how the tray fills and empties**<br>
  P0 · Mechanical · 5 h · after MC-13<br>
  Demonstrate a repeatable intake-to-tray route or explicitly classify it as preload only. Specify gate operation, ball metering and recovery access. Verify two consecutive reload and empty sequences without hand placement for any automatic claim.

- [ ] **MC-16 · Sweep the robot through real poses**<br>
  P0 · Kinematics · 6 h · after MC-13<br>
  Recover travel limits for the rotating turret, intake, moving hopper and gate. Sweep loaded and empty, including service access, transport and applicable field envelopes. Check the 556.54 mm ball top in the correct ground frame.

- [ ] **MC-17 · Replace nominal gaps with tolerance margins**<br>
  P0 · Kinematics · 4 h · after MC-14, MC-16<br>
  Include ball variation, fabrication, bearing play, belt wander and support deflection. Recheck the nominal 0.4464 mm cross-feed gap. Every unintentional gap must stay positive or trigger redesign. Include trimmed wall contacts.

- [ ] **MC-18 · Finish hardware and service model**<br>
  P1 · Mechanical · 4 h · after MC-13<br>
  Choose fastener sizes, retention and access. Verify edge distance, grip, head clearance and tool paths. Produce a remove, reuse, add and spare list with counted instances and missing vendor IDs.

## Day 4 · Calibrate the ball and roller model

- [ ] **MC-19 · Characterize real game pieces**<br>
  P0 · Test · 4 h · after MC-01<br>
  Measure new and worn ball size, mass, rolling threshold, rebound and load versus compression against actual surfaces. Store method, units and repeats. Reserve separate balls for validation.

- [ ] **MC-20 · Check the roller pinch points**<br>
  P0 · Test · 5 h · after MC-19<br>
  Use a guarded roller fixture. Measure entry force, slip, damage and transit for the 8.11 mm handoff and 9.89 to 10.14 mm nominal overlaps. Map permissible compression against speed and wear. Reject unexplained intersections.

- [ ] **MC-21 · Calibrate the tray model**<br>
  P0 · Simulation · 5 h · after MC-19<br>
  Add walls, actual opening motion, off-center releases and frame acceleration. Compare retention, exit times and drop trajectories with held-out trials. Report prediction error and uncertainty. Reject a grade that fails physical retention or clearance.

- [x] **MC-22 · Build a continuous contact model**<br>
  P0 · Simulation · 6 h · after MC-14, MC-15, MC-20<br>
  Start with the original intake, powered separator, hopper floor and both inlets. Add the alternative tray, belt and single ramp. Log every ball from entry to exit, stall location, compression and loss. Conserve ball count and flag numerical penetration.

- [x] **MC-23 · Verify numerical stability**<br>
  P1 · Simulation · 4 h · after MC-22<br>
  Halve the time step and refine contact proxies. Compare transit and stall decisions on the same seeds. Flag changed decisions and trace each simulated surface back to an occurrence and CAD revision.

## Day 5 · Compare the full robot with both outlets counted

- [x] **MC-24 · Freeze the comparison protocol**<br>
  P0 · QA · 3 h · after MC-21, MC-22<br>
  Define usable capacity as balls accepted, retained through a fixed motion and subsequently delivered. Fix fill pattern, duty cycle, orientations, test horizon, stall timeout, recovery rule, scoring thresholds and held-out seeds before optimizing.

- [ ] **MC-25 · Establish the original robot baseline**<br>
  P0 · Simulation · 5 h · after MC-24<br>
  Measure both outlets together and separately. Use identical intake and motion inputs for both designs at low, partial and full load. Save delivered balls/s, latency percentiles, jams per 100 balls, losses and capacity with paired intervals.

- [x] **MC-26 · Explore competing mechanisms**<br>
  P1 · Optimization · 6 h · after MC-17, MC-25<br>
  Compare the stock separator, a passive guide and active transverse feed. Vary slope, guide radius, belt position and speed. Screen at least 100 variants for interference and mass. Recheck finalists against exact CAD and retain rejected cases.

- [ ] **MC-27 · Run a blind paired comparison**<br>
  P0 · QA · 4 h · after MC-25, MC-26<br>
  Run finalists and the stock robot on untouched cases. Report absolute and relative changes with confidence intervals. Separate improved routing from the throughput lost with a second outlet removed. Keep the baseline if evidence is inconclusive.

- [x] **MC-28 · Make failures inspectable by agents**<br>
  P1 · Evidence · 3 h · after MC-27<br>
  Publish matched camera views, motion traces, first-contact IDs, worst clearance and jam replay with model and seed hashes. Stage the assembly separately from measured or simulated motion. Reproduce the worst case from one MCP request.

## Day 6 · Qualify the hardware and gate release

- [ ] **MC-29 · Check mass, resilience and mounting**<br>
  P0 · Structural · 6 h · after MC-17, MC-18, MC-19<br>
  Apply measured or sourced mass properties to both assemblies. Report CG change, inertia, missing materials and fully loaded mass. Check plate deflection, joint shear, bearing, pullout and fatigue under agreed braking and impact cases.

- [ ] **MC-30 · Generate an auditable prototype packet**<br>
  P0 · Manufacturing · 5 h · after MC-03, MC-13, MC-18, MC-29<br>
  Export revised STEP, flat patterns, stock and cut lists, tolerances, hole callouts, fastener schedule, belt spec and a vendor-linked delta BOM. Reopen all parts and reconcile quantities with the assembly. Distinguish reference geometry.

- [ ] **MC-31 · Test the prototype against the baseline**<br>
  P0 · Test · 6 h · after MC-20, MC-27, MC-30<br>
  Repeat the frozen load and discharge protocol with real hardware, including low-friction, worn-ball and abrupt-stop trials. Compare to held-out predictions. Record jams, wear, loose joints, repeatability, video and discrepancies.

- [x] **MC-32 · Gate release and automate replay**<br>
  P0 · QA · 5 h · after MC-03, MC-05, MC-08, MC-10, MC-27, MC-31<br>
  Run small mechanical fixtures on each change and a private full-size benchmark nightly. Block on new invalid geometry, unresolved load paths, insufficient margins, lost balls or missing evidence. Return a machine-readable decision with all blockers and a rollback revision.
