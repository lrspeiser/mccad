# What is worth changing on a 2025 robot?

> **Follow-up** · The [articulated study](intake-motion.md) supersedes the pickup assumptions below. The proposed 2046 intake on 971 misses floor pieces at this height. Both swaps need more work at the receiver.

**First try moving the pickup stops.** Outpace found a promising layout with Team 2046's intake on Team 971's chassis. On a common, fixed route, that layout can reach two floor pieces the other three configurations miss. After moving the pickup stops, the unmodified 2046 robot matches the hybrid's modeled L1 output. There is no evidence that this swap improves competition performance.

[Download the 2,040-row CSV, inputs and simulation traces](../examples/reefscape-study.zip) · [Compare pickup stops](../examples/milestones/74-pickup-stops.mp4) · [See the original CAD](../examples/milestones/71-robot-recognition.mp4) · [Inspect the two transfers](../examples/milestones/72-intake-swaps.mp4) · [Watch the field and rail checks](../examples/milestones/73-field-and-fatigue.mp4) · [Try three-view CAD](../examples/milestones/70-three-views.mp4)

The **0.19.16 development preview** adds workspace MCP and HTTP tools for these experiments. The public Mac download predates the study. The Mac viewer displays exported hybrids with the imported host in slate and the replacement in teal. The Checks pane keeps the interface work open. Both teams authored their respective machines. All changes, simulations and assumptions are Outpace experiments.

## Inputs and choices

- **Team 971, Fiddler.** The [team announcement](https://www.chiefdelphi.com/t/971-cad-release-2025/504817) and [Spartan Robotics archive](https://www.spartanrobotics.org/cad) identify the [competition ZIP](https://drive.google.com/file/d/1CxeZtvw5vmnXoe53oGGUTyVnzs-kqnLM/view). Extract `Main Robot Assembly.step`. The STEP contains 2,788 occurrences including two solid field-of-view references. Exclude those cones explicitly. Group `1.2` contains 169 intake occurrences including the pivot plates. Forward is +X, up is +Z.
- **Team 2046, Bearracuda.** The [team release](https://www.chiefdelphi.com/t/frc-bear-metal-2046-2025-robot-cad-release/501434) links the [Bearracuda STEP](https://drive.google.com/file/d/1I0K9taomuksYMKQDAjpI5XGw-cMnoTFW/view?usp=sharing), also indexed in the [2025 robot study dashboard](https://dmeglan.github.io/frc2025-reefscape-dashboard/). The file name spells it `_Bearacuda.stp`. Its 3,374 occurrences include 174 in `1.3` and 110 in `1.6`. Forward is +Y, up is −Z. I paired the roller and pivot groups for this exercise and left the indexer on the receiving robot.

The import audit found **11 occurrences flagged as invalid and 163 without triangles on Fiddler**, plus **21 flagged as invalid and four empty STEP products on Bearracuda**. Empty entries retain their product addresses in import metadata and have no physical bounds. A failed kernel validity check does not establish what is wrong with the real part. Review these flags before relying on contact results.

The host keeps its other systems and loses its original intake. Each new module retains its internal geometry and rigid transforms. All coordinates below use the wheel-centered ground frame, +X forward and +Z up. Wheel centers, ground offsets, module boundaries, roller selections and the assumed release location are review inputs. Recognition proposes roles using product names, repeated corner groups and member labels. It returns evidence, unknowns and construction references. It cannot infer every interface from a STEP product name.

The videos show selected STEP meshes in their original poses, with small detail omitted. The exploded assembly sequence and module insertion are illustrations. The fit screen uses all selected occurrences, including ones with no mesh. The L1 video replays the recorded trajectory and support model.

## The experiment

| Configuration | Pickup height in supplied pose | Fixed pickup stops | Retargeted stops | Review decision |
|---|---:|---:|---:|---|
| Fiddler | 150.5 mm | 1 drop | 1 drop | Need a deployed intake pose |
| Bearracuda | 13.3 mm | 1 drop | 3 drops | Check extension and width in motion |
| Fiddler with Bearracuda intake | 63.3 mm | 3 drops | 3 drops | Inspect mount and handoff |
| Bearracuda with Fiddler intake | 150.5 mm | 1 drop | 1 drop | Fails pickup height and width |

1. At the original location, a bottom plate intersects Fiddler's bumper foam by approximately 37,290 mm³. The reverse transfer places a 971 pivot plate through 184 mm³ of modeled bumper fabric. These are individual positive-volume intersections. Neither is a full contact analysis.
2. Outpace tried 17 forward translations from 0 through 320 mm and six lifts from 0 through 50 mm in each direction. The resulting 204 distinct rigid layouts each received ten different support sections. Of the 2,040 combinations, **65 passed across 22 distinct placements**, all on Fiddler. After early rejection for separation, floor or rail failures, 113 combinations reached the field routine. Candidate IDs distinguish support dimensions as well as poses. The program exports CAD on demand. It does not generate 2,040 distinct robot STEP files.
3. The field and structural screens reject below-floor placement, a high roller, an oversized envelope, an unresolved cross-group bounding-box conflict or inadequate support. The example limits of 950 mm width, 1,100 mm forward reach, 115 mm roller height, 2 mm ground clearance, 1 mm separation and 60 kg mass are study choices. Box overlap can reject a workable placement. No collision-free insertion path is implied.
4. Among passing combinations, prioritize coral points, pickups, shorter time, then lower mass. One finalist per direction and both parents get the independent solver runs. If all candidates in one direction fail, the report still preserves a rejected example. Recommendations are restricted to passing finalists. A recommendation is a layout to inspect.
5. `swap-1-954` combines 2,617 retained occurrences with 284 transferred ones. It moves the intake forward 200 mm and up 50 mm. `swap-2-145` is the rejected reverse concept with a 280 mm shift. Both need physical mounts. The reported clearance actually establishes separation, so neither robot can operate in the exported state.

### What survived export

Outpace reopened each STEP AP242 export and compared every component identity and placement with the requested transform. The largest translation difference was below 0.001 mm in both. Surface equivalence and mechanical fit remain open.

| Host | STEP placements verified | Mac viewer objects | Invalid occurrences carried over |
|---|---:|---:|---:|
| 971 | 2,901 | 2,738 | 11 |
| 2046 | 3,259 | 3,259 | 21 |

The missing 163 viewer objects have no display triangles. Open the `export.json` in each candidate directory for its counts, STEP hash and check scope. The Mac preview keeps the rejected layout available with its failure reasons.

### The route changes the conclusion

At the first stop, x = 6.560 m, the coral center is at x = 7.380 m. The modeled roller on the original Bearracuda sits 605 mm ahead of the chassis center. That leaves a 215 mm gap, outside the selected 120 mm pickup tolerance. The hybrid roller reaches 805 mm ahead, leaving just 15 mm. Moving Bearracuda to x = 6.775 m at both stops lets it do the same job. The adjusted runs take 10.76 s for Bearracuda and 10.67 s for the hybrid. The 0.09 s difference is too small to motivate a hardware change with these assumptions. The parent still exceeds our chosen width limit in the supplied pose.

For 971, the first thing to resolve is deployment. Reaching farther forward cannot fix the roller height in this export. Obtain a deployed pose or define the physical pivot, range of motion and stops before scoring the real mechanism. Then check the swept volume and actual coral transfer. Changing the release or pickup assumptions may reverse the result.

### Interpreting the predictions

The [2025 FIRST manual, sections 5 and 6](https://firstfrc.blob.core.windows.net/frc2025/Manual/HTML/2025GameManual.htm) supplies the field dimensions, L1 lip height and coral scoring values. The reef location follows [Team 6328's field constants](https://github.com/Mechanical-Advantage/RobotCode2025Public/blob/main/src/main/java/org/littletonrobotics/frc2025/FieldConstants.java). The field is a full-size planar approximation with two reefs, corner cuts, central support keepouts and configurable stationary blockers. A fixed-heading rectangular footprint sweeps every segment. The drive model integrates acceleration, voltage sag and braking in 20 ms increments. The test uses one preload, two floor pieces and a rearward drop onto one blue reef face. Changing the pickup stop targets the nearest piece with the selected roller. The body envelope and roller pick height use the supplied pose throughout.

The model assumes a 1 s pickup, ideal internal transfer, a 0.8 s release and a release point 1.15 m behind the robot center at 0.68 m height. The release extension is hypothetical and is excluded from the drive envelope. A simplified gravity drop checks a trough capture window. The count excludes leave, other levels, algae, climb, defense, rebounds, steering dynamics, tracking errors, handoff failures and moving-mechanism collisions. The 15 s routine is a benchmark with chosen piece positions. It cannot predict an official match score.

Both robots use identical illustrative 50 kg retained mass, 5 kg intake and aggregate motor assumptions. CG and yaw inertia are estimates from the specified dimensions, mass inputs and module envelope. MuJoCo and SciPy independently integrate the same sprint and turn equations. ngspice replays nominal current on the supply model. The 75 grip, voltage and resistance conditions per case reuse the drive equations. Agreement measures numerical consistency. No field replay ran through a full articulated robot physics simulator.

The leading support model has two solid rectangular rails, each 280 × 12 × 18 mm. The span is the 200 mm shift plus an assumed 80 mm standoff. The model includes rail weight and shares the 5 kg vertical payload equally. A 10-element Euler–Bernoulli solution checks analytical bending and deflection. The 1 to 2.5 g load cycle, 1.6 stress concentration, assumed material properties, Goodman mean-stress correction and single-slope fatigue estimate give **1.14 mm deflection**, **43.8 MPa peak stress** and approximately **0.000029 Miner damage at 100,000 cycles**. This simplified cantilever model excludes joints, local buckling, welds, fasteners and multiaxial loads. The proposed rails are analytical sections, absent from the installed CAD. These estimates cannot establish service life or safe load.

## Use through MCP and HTTP

| Workspace tool | POST path | Result |
|---|---|---|
| `robot_subsystems` | `/v2/robots/subsystems` | Paged role guesses, matched names, counts and physical bounds |
| `robot_hybrid_study` | `/v2/robots/fleet` | Two to six installed STEP sources, ordered swaps, up to 8,192 combinations per study and 1,800 placements |
| `robot_hybrid_export` | `/v2/robots/export` | Candidate ID and signed study handle to STEP, GLB or both, including rejected layouts |
| `robot_field` | `/v2/robots/field` | A route, its events and the time history for a declared robot |
| `robot_mount_check` | `/v2/robots/mount` | Static and cyclic checks for the two proposed rails |
| `image_trace`, `image_to_cad` | `/v2/picture/trace`, `/v2/picture/preview` | [Three aligned views or separately photographed parts](vision-and-robots.md) |

Use the full workspace server for cross-source work. Project-scoped chat retains its native-revision restriction. The existing Mac robot picker is for saved native swerve revisions. The fleet study uses workspace MCP/API. Supply `request` as the MCP parameter and the unwrapped object as the HTTP JSON body.

1. Install the two STEP files in the same workspace using `artifact_register` in chunks then `cad_import`, or run the import commands below. Reuse stored digests for later runs. The [example](../examples/reefscape.py) pins these precise exports and names every hand-selected datum. For a different export, inspect the tree again.
2. Call `robot_subsystems` with the installed `source` digest. Review the evidence before setting `modules`, `pickup` and frame axes. Only recognized construction references can be omitted. A roller group alongside an intake requires explicit review.
3. Submit the common mission and robots to `robot_hybrid_study`. Retrieve `study.json`, `candidates.json`, `inputs.json`, `*-field.json`, `*-alternate.json`, solver traces and electrical results through `artifact_read`. Keep the signed handle in the originating workspace.
4. Call `robot_hybrid_export` with that handle, the chosen `candidate` and `format="both"`. Read `assembly.step`, `assembly.glb`, `placements.json` and `design-checks.json`. In the desktop MCP session, pass the export handle to `desktop_present`. STEP readback compares occurrence IDs and placements. It does not certify surface fidelity.

```sh
uv sync --extra arena --extra vision
export MCCAD_OUT="$PWD/out/reefscape"
uv run python -m mccad.imports --install "/path/to/Main Robot Assembly.step"
uv run python -m mccad.imports --install "/path/to/_Bearacuda.stp"
uv run python -m examples.reefscape "$MCCAD_OUT" --export both
uv run python -m examples.reefscape_report "$MCCAD_OUT" results.zip
unzip -q results.zip -d results
uv run python -m examples.reefscape_replay results stops.mp4
```

To review without the CAD files, extract the [study archive](../examples/reefscape-study.zip) and open `candidates.csv`. Filter for blank failures. Find the rail dimensions in `width_mm` and `height_mm`, the count of overlapping boxes in `box_pairs` and the predicted L1 count in `scored`. An empty score means the field test did not run. The archive includes the field event logs, independent drive checks and export audits. With Pillow, FFmpeg and Arial or DejaVu Sans installed, the replay command also works on this download. Retain receipts privately for MCP access to the original workspace.

The example requires ngspice on the server PATH or in its packaged runtime. Allow multiple gigabytes of local working space and tens of minutes for initial import of highly detailed robot models. Keep source and derived full CAD local. The repository includes replayable inputs and videos.
