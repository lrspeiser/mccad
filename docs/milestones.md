# Assembly films

At each major design milestone, publish a short, silent MP4 with the example and show it in the progress update and handoff. Start with a blank workspace, add the actual modeled parts in assembly order, and hold the finished design. Include a view of moving joints when applicable. Keep rendering optional and outside the solver. No CAD interface or interactive viewer is required.

## 04 · Installed laboratory instrument

[Watch the 16-second assembly](../examples/milestones/04-installed.mp4) · [Source geometry and checks](../examples/installed/results/lab.zip) · [Functional brief](../examples/installed/lab.json)

The plate receives two trays, populated boards and lids. The camera follows the eight fastener stacks under the plate, then returns to the complete 61-part assembly. Modeled mass excludes unmodeled items. Finishes, insertion paths and screw turns are illustrative. The film does not verify tool access, thread engagement or safe assembly procedures.

## Reproduce the film

Use a separate Python 3.11 environment for the renderer. Install FFmpeg with libx264, ffprobe and Helvetica Neue or DejaVu Sans. Run from the project root.

```sh
uv venv --python 3.11 .tools/film
uv pip install --python .tools/film/bin/python bpy==4.5.3 numpy==1.26.4 pillow==13.0.0
.tools/film/bin/python -m examples.film.render examples/installed/results/lab.zip \
  .tools/film04 --width 1280 --fps 24 --samples 12
.tools/film/bin/python -m examples.film.encode .tools/film04 examples/milestones/04-installed.mp4
```

CPU rendering is the default. Add `--device METAL` to the render command on a compatible Mac. Use a fresh frame directory after changing render settings or code. Preview individual frames by passing `--only 0 90 270 383` to the renderer and `--preview 0 90 270 383` to the encoder. Omit both options for the full film.

New installed-instrument builds include `sequence.json`. For the original 0.4 archives the renderer derives the same tracks from `plan.json`. It verifies the archive member hashes, the placement digest and a one-to-one match between occurrence IDs and tracks. Each transform ends at the world pose computed by the model compiler. The renderer uses the exported part STL meshes with those transforms. The encoder counts seated parts from track end times and checks the decoded frame count and dimensions. Review the first frame, every stage transition and the last frame before publishing.

## 04 · CAD and fit replay

[Watch the replay](../examples/milestones/04-cad.mp4) · [Intermediate solids and plate sections](../examples/milestones/inspection.zip) · [Exact feature list, quantities and evidence](../examples/milestones/evidence.json)

Outpace recompiled the lab inputs, matched the resulting feature graph and placements to the original package and inspected its assembly STEP. The 113 operations were 13 boxes, 46 cylinders, two regular prisms, 37 cuts and 15 unions. Wire views come from boundary edges of the solids. They illustrate the computational model without implying an interactive sketch history.

| Definition | Instances | What the model represents |
|---|---:|---|
| Mounting plate | 1 | Stock blank minus 12 bores |
| Flanged tray | 2 | Pocket, connector notch, eight drilled posts and four mounting ears |
| Lid | 2 | Cover, tab and four holes |
| PCB | 2 | Drilled substrate with a separate electrical design |
| Connector | 2 | Simplified box for placement and plug access |
| Resistor | 4 | Simplified chip body |
| Internal screw | 16 | Head and shaft approximation |
| M4 socket screw | 8 | Shank, head and hex recess |
| M4 washer | 16 | Ring |
| M4 hex nut | 8 | Hex prism with a bore |

The previous assembly study compared two cooling limits. A 48 °C target ruled out a 49.97 °C prediction and selected the larger 47.84 °C housing. That changed the mounting pattern automatically. The original final run had one verified trial and no recorded solid collision. The replay **deliberately** pairs the earlier plate with the new assembly, triggering eight collisions. Each bolt misses its old axis by 6.325 mm. The common volume totals 638.37 mm³. Replacing the plate with the regenerated one restores zero overlap and a 0.25 mm radial gap. The film displays a section through one joint. Its red and teal overlays are offset for visual separation.

Run from the repository root after the [normal setup](revisions.md) and the film installation above. The evidence worker uses the project environment. Blender uses the isolated renderer environment.

```sh
uv run --locked python -m examples.film.evidence .tools/evidence
.tools/film/bin/python -m examples.film.replay .tools/evidence examples/milestones/04-cad.mp4
```

## 05 · Display stand design review

[Watch the design review](../examples/milestones/05-stand.mp4) · [Assumptions and results](stand.md) · [All three designs](../examples/stand/display-stand.zip)

The film shows the rejected 140 mm rise, wire edges extracted from the STEP, three real assemblies, the dado joint, assembly from an empty workspace, the laptop and monitor and the final projected clearance. Color, grain, screen treatments and insertion timing are illustrative. The hardware geometry in the fit scene uses rectangular proxies.

```sh
uv run --locked python -m examples.stand_runs out/stand-demo
uv run --locked python -m examples.stand_scene .tools/stand-film out/stand-demo
.tools/film/bin/python -m examples.film.stand .tools/stand-film out/stand.mp4 --results out/stand-demo
.tools/film/bin/python -m examples.film.stand_poster .tools/stand-film out/stand-demo
uv run --locked python -m examples.stand_pack out/stand-demo out/display-stand.zip
```

Use a fresh frame directory per run. The renderers in this guide are examples tailored to the recorded designs. A new design family needs its own camera, captions and assembly order. Preserve the distinction between the solver's checks, a deliberate failure demonstration and physical tests.

## 06 · Shapes generated from loads and obstacles

[Watch the engineering review](../examples/milestones/06-topology.mp4) · [Inputs, check results and STEP files](topology.md)

The first shot shows supports, loads and a clearance envelope. The animation uses the solver's recorded density samples every two iterations. It displays the trial geometry and the stress field recovered from the stiffer design's STEP file. The final assembly begins on a blank background. Screw rotation and surface finishes are illustrative. The fixture shot shows two independent load cases together to locate both force inputs.

After generating the packages with `uv run --locked --extra fea python -m examples.topology_runs out/topology`, run the following commands with the isolated film environment above. Use a fresh directory on every geometry change.

```sh
.tools/film/bin/python -m examples.film.transfer_render .tools/transfer --results out/topology
.tools/film/bin/python -m examples.film.transfer .tools/transfer out/transfer.mp4 --results out/topology
.tools/film/bin/python -m examples.film.transfer_poster .tools/transfer out/topology/comparison.jpg --results out/topology
```

## 07 · Motion and joint loads

[Watch motion and the Mac stand](../examples/milestones/07-motion.mp4) · [Watch the fastener study](../examples/milestones/07-joints.mp4) · [Motion evidence](motion.md) · [Stress evidence](strength.md)

The first film assembles the lab cover, replays the rejected direction against a reserved rack volume and opens the same leaf the other way. The laptop section uses the original walnut riser, simplified device models and the side section through the deck. The laptop base and rack are illustration aids. The simulated lid motion uses the moving frame from the verified package. The second film assembles the plate, shows maximum shear over the intact fine mesh on the same scale for three trials, and assembles the four-anchor alternative. Physical finishes, insertion paths and playback speed are illustrative.

Use the film environment above, from the repository root. Add `--device METAL` to each render command on a compatible Mac. If you change a model, use a fresh frame directory.

```sh
.tools/film/bin/python -m examples.film.access_render .tools/film07
.tools/film/bin/python -m examples.film.access .tools/film07 examples/milestones/07-motion.mp4
.tools/film/bin/python -m examples.film.joints_render .tools/film07
.tools/film/bin/python -m examples.film.joints .tools/film07 examples/milestones/07-joints.mp4
```

## 08 · What happens when one rivet is missing?

[Watch the 32-second film](../examples/milestones/08-splice.mp4) · [Evidence and assumptions](splice.md) · [Selected assembly](../examples/splice/results/robot.zip)

The film assembles the exported part meshes, releases one connection in the model, and shows plate stresses and individual fastener loads from the first force case. Both stress maps use the same 0–30 MPa scale. The comparison uses the actual 40 and 44 mm designs. The inspection uses synthetic measurements. The last assembly uses a second brief for a duct panel. Gold marks the clearance envelopes of the rivets before setting. The paths are illustrative. A real blind rivet is permanent.

Use the film environment above and a fresh frame directory. Add `--device METAL` to the render command on a compatible Mac.

```sh
.tools/film/bin/python -m examples.film.splice_render .tools/film08
.tools/film/bin/python -m examples.film.splice .tools/film08 examples/milestones/08-splice.mp4
```

## 09 · A panel that tolerates one lost attachment

[Watch the 37-second film](../examples/milestones/09-service.mp4) · [Inputs, results and limits](service.md) · [Original assembly](../examples/service/results/four.zip) · [Selected assembly](../examples/service/results/robot.zip)

The first sequence builds the 49-part control. The four-bolt panel exceeds the revised limits with one corner released. The second sequence fits revised support strips to a matching panel in the 57-part assembly. Both sequences use the issued meshes and poses. Production assembly paths and physical finishes need verification.

The deformed shapes use fine-mesh vertex displacement from each archive. The animation ramps the static load for visibility. This does not predict time or vibration. Robot frames show the same scale and 80× amplified shape. The final lab shot uses a smaller color range and 280× amplification. The tabulated limits use the larger of two mesh results.

Use the film environment above. Add `--device METAL` on a compatible Mac. Use a new directory after any model or sequence change.

```sh
.tools/film/bin/python -m examples.film.service_render .tools/film09
.tools/film/bin/python -m examples.film.service .tools/film09 examples/milestones/09-service.mp4
```

## 10 · A four-module WCP X2 base

[Watch the 16-second assembly](../examples/milestones/10-swerve.mp4) · [Parts, drawings and limits](swerve.md) · [MCP request](../examples/swerve/drive.json)

The film starts with the four rails, places the upper gussets, raises the four WCP modules into place and seats the mounting screws. The camera follows one corner from above and below. Outpace generates the frame meshes and transforms. The module meshes come from WCP's pinned model with the same motor simplification used for the final STEP. The gold screw finish highlights the attachment pattern. Colors and timing are illustrative.

Run the [detailed build](swerve.md) first. Reuse the Blender environment above. The following commands render the checked 27 in example.

```sh
uv run --locked python -m examples.film.swerve mesh out/wcp-x2-drive .tools/film10
.tools/film/bin/python -m examples.film.swerve render out/wcp-x2-drive .tools/film10 --device METAL
.tools/film/bin/python -m examples.film.swerve encode out/wcp-x2-drive .tools/film10
```

## 11 · The pan, battery, controls and bumpers

[Watch the 33-second assembly](../examples/milestones/11-outfit.mp4) · [Fitted base and shop packet](outfit.md) · [MCP brief](../examples/outfit/drive.json)

The fitted base uses the same vendor mesh pipeline. At 15 seconds the film isolates two straps and two braces at the recorded [rejected placements](../examples/outfit/results/interference.json). At 17 seconds the braces change to the final placements. The brace solids are identical across those trials. Only the locations and mating drill patterns changed. The [intersection report](../examples/outfit/results/drawing-check.json) measures each pairing in both layouts. Subsequent stages show the battery cradle, simplified equipment, decks and bumper segments. Assembly paths and color finishes are illustrative.

Run the [detailed build](outfit.md#generate-with-an-agent) first. Use an empty frame directory when preparing new geometry. The renderer resumes existing PNGs. The camera and titles are for the 27 inch example.

```sh
uv run --locked python -m examples.film.swerve mesh out/wcp-x2-fitted .tools/film11
.tools/film/bin/python -m examples.film.outfit out/wcp-x2-fitted .tools/film11 --device METAL
.tools/film/bin/python -m examples.film.outfit out/wcp-x2-fitted .tools/film11 --encode examples/milestones/11-outfit.mp4
```
## 12 · Mixtape

[Watch the film](../examples/milestones/12-mixtape.mp4) · [Read the verification report](mixtape.md)

The first 16 seconds assemble Team 971’s geometry, remove the second station and seat the new parts and two ball proxies. The ending separates the clearance correction, the isolated tray experiment and the STEP validity check. The inserted parts use CAD transforms. The animation stages motion for inspection. It does not simulate assembly order, fasteners or ball motion.

Use the film environment above and the exact installed source. Set `src` and build the two packages as described in the [guide](mixtape.md). Use a fresh working directory. Render CPU by default or append `--device METAL` to the two assembly commands.

```sh
work=.tools/film12
mkdir -p "$work"
ln -s "$PWD/out/assemblies/$src/library" "$work/library"
uv run --locked --extra motion python -m examples.mixtape_runs "$work/chosen"
uv run --locked python -m examples.check_mixtape "$work/chosen" --meshes
.tools/film/bin/python -m examples.film.assembly "$work/library" "$work/final-motion" film --samples 3
.tools/film/bin/python -m examples.film.assembly "$work/library" "$work/final-render" examples/mixtape/views.json --samples 12
.tools/film/bin/python -m examples.film.mixtape "$work"
```

The original render used tessellations made before STEP export. The replay reconstructs the added meshes from the individual STEP files. Use the published camera and captions only with this version of the study. Verify 336 frames at 12 fps and inspect the before and after views.

## 13 · STEP readback

[Watch the 14-second film](../examples/milestones/13-step-readback.mp4) · [Verification report](step-readback.md)

The film shows the two Kraken X44 definitions and the full reopened robot. The prior flagged poses are reproduced in the source and match the STEP readback.

## 14 · Editing an imported fixture

[Watch the 15-second film](../examples/milestones/14-assembly-edit.mp4) · [MCP and HTTP guide](assembly-edit.md)

The nested fixture assembles, then loses its shipping guard. The carriage and pins move as a group. A replacement adapter and probe stop come from separate files. To reproduce the film, run the fixture example into a fresh directory and pass it to `examples.film.exchange` in the film environment.

## 15 · Mixtape prototype qualification

[Watch the 21-second milestone](../examples/milestones/15-mixtape-qualification.mp4) · [Evidence and task status](mixtape-qualification.md)

The cassette assembly uses exported STEP geometry. The final top-down sequence displays rigid-ball positions from the worst recorded development replay. The program renders the staged CAD separately from the timed simulation trace.

## 16 · Mixtape digital validation

[Watch the 23-second milestone](../examples/milestones/16-digital-validation.mp4) · [Validation evidence](mixtape-digital.md)

The film builds the cassette from real STEP-derived geometry, compares the three full-frame Onshape views, and follows recorded ball positions from matched MuJoCo runs. Circles mark solver contact positions and a cross marks a recorded jam. The final shot records the digital clearance deficit and the numerical sensitivity. The physical build is still in review.

## 17 · Design and revise a cargo robot

[Watch the 24-second assembly](../examples/milestones/17-robot-trial.mp4) · [Try it through MCP](robot-trial.md)

The film uses the model meshes and assembly positions from the two signed robot revisions. It builds up the chassis and controls, then seats the cargo platform and payload. The final comparison shows the thicker deck selected when the agent reduced the allowed sag. The offline assembly film shows the X2 mounting interfaces. The detailed vendor modules can be added using the pinned local STEP.

## 18 · From sketch to checked STEP

[Watch the 19-second replay](../examples/milestones/18-first-part.mp4) · [Fixture and checks](first-part.md)

Outpace solves the outline and bore, builds solids, reports exact overlap after a dimension change and commits a repaired layout.

## 19 · From a CAD upload to checked AP242

[Watch the 15-second replay](../examples/milestones/19-cad-exchange.mp4) · [STEP, source files and readback](../examples/cad-exchange.zip)

The nested fixture arrives as an inch-based STEP. Outpace checks the upload, normalizes to millimetres, applies the same assembly edit commands as the earlier fixture demo and reopens an AP242 export. The final caption uses the fresh readback report. The staged movement illustrates the sequence of edits. [Reproduce the exchange](assembly-edit.md#reproduce-the-non-robot-fixture)

## 20 · Design and apply a part in Mac CAD Chat

[Watch the 15-second replay](../examples/milestones/20-desktop-chat.mp4) · [Download the selected STEP and evidence](../examples/chat-plate.zip)

The replay uses a real saved conversation and the two corresponding GLBs. The user asks for an 80 × 45 mm plate with a 6 mm through hole. Outpace displays the 8 mm and 10 mm solids and their measured model masses. The user applies the 8 mm option, exports STEP and reopens the app with the conversation and revision intact.

## 21 · Constrained line-and-arc sketch

[Watch the 24-second replay](../examples/milestones/21-constrained-sketch.mp4) · [Download STEP and evidence](../examples/arc-guide-fixture.zip) · [Edit this fixture](constrained-sketch.md)

The fixture starts on an empty workspace. A line-and-arc sketch becomes a drilled solid alongside a separate stop. Extending a named dimension creates a measured clash. The replay shows two passing repairs and the selected assembly with a 5 mm gap. Model lines come from the part STEP. Solid views use the signed preview GLB files.

## 22 · Counterbore fixture and feature order

[Watch the fixture replay](../examples/milestones/22-feature-stack.mp4) · [Download the STEP files and editable source](../examples/counterbore-fixture.zip) · [Edit the fixture](feature-stack.md)

Two mirrored stock blanks are thickened, drilled and finished. The drill depends on the raised top face. Moving it earlier produces a named dependency error. Compare square and beveled versions with deeper counterbores, then see the accepted two-part STEP. Each rendered shape comes from a checked GLB.

## 23 · Portable native project

[Watch the 22-second handoff](../examples/milestones/23-portable-project.mp4) · [Open the Outpace project](../examples/sensor-fixture.mccad) · [Download the STEP evidence](../examples/sensor-fixture-deliverables.zip)

Two sensor plates go from a brief to two accepted revisions, then travel as editable native source to a separate workspace. The recipient recovers the requirement and ancestry, widens the plates, and exports the new assembly. Gmsh verifies the same 21 mm gap before and after transfer and a 15 mm gap after the edit.

## 24 · Checked merge of independent edits

[Watch the 23-second merge replay](../examples/milestones/24-branch-merge.mp4) · [Download the merged Outpace project and STEP](../examples/merged-fixture.zip) · [Branch and merge guide](branch-merge.md)

Two workspaces edit the same fixture. One widens the plates and the other moves the rear plate. Outpace identifies a separate same-field conflict and catches 576 mm³ of overlap when combining the independent edits. The repaired merge preserves both parents. Gmsh reopens its two solids with an 8 mm gap.

## 25 · Native mates and a checked guard assembly

[Watch the sensor guard replay](../examples/milestones/25-native-mates.mp4) · [Download the editable project and STEP files](../examples/mated-sensor-guard.zip) · [Read the mate workflow](native-mates.md)

A hinge and a nested slider position a guard arm and its sensor. The fixture exposes a contradictory fixed connector and a 45° stop interference. Moving the stop's datum resolves the same pose. The accepted 90° position has four verified STEP solids and two measured clearances.

## 26 · Continuous clearance and native motion playback

[Watch the 22-second replay](../examples/milestones/26-native-motion.mp4) · [Download STEP and evidence](../examples/sensor-guard-motion.zip) · [Run the same motion case](native-motion.md)

Both end poses pass, but the original stop and arm share 217.2 mm³ halfway through the hinge and slider path. Moving the stop datum and rerunning the same trajectory proves at least 0.300 mm of clearance across the five checked pairs. The film uses the actual part meshes and solved poses. The Mac inspector jumps to the exact witness and reveals its verified STEP.

## 27 · STEP-backed drawing handoff

[Watch the 26-second replay](../examples/milestones/27-shop-drawing.mp4) · [Download PDF, STEP and section DXF](../examples/counterbore-shop-drawing.zip) · [Drawing workflow](shop-drawings.md)

The mounting fixture starts with two 10 mm blanks. The drawing plan flags the 12 mm requirement. The edited native plates measure 12 mm and show the four counterbored openings on each part. Outpace generates assembly and part views, the opening table, and a section through the seats. The DXF section reopens as closed geometry.

## 28 · Static fastener fit and degraded load cases

[Watch the 26-second replay](../examples/milestones/28-bolt-joint.mp4) · [Download native STEP and case reports](../examples/inspection-rail-joint.zip) · [Joint check workflow](bolted-joints.md)

The rail joint starts with four M4-size bolts. The intact case screens within the supplied limits, and removing one bolt puts a neighbor above the assumed slip limit. M5-size bolts on the original pattern still exceed the revised limit. Widening the pattern reduces the one-bolt-loss demand to 913 N versus the 975 N input. The replay uses the exact checked CAD and hides the selected bolt and nut when illustrating the missing-site case.

## 29 · Revision-pinned parts and vendor worksheet

[Watch the 24-second replay](../examples/milestones/29-vendor-bom.mp4) · [Download STEP, BOM and order worksheets](../examples/sensor-fixture-purchasing.zip) · [Catalog workflow](vendor-bom.md)

A fifth mount increases screw demand from 24 to 30 pieces across six fixtures. The BOM retains the unchanged hardware references and flags the two changed plate definitions for stock review. After that review, the order worksheet accounts for two screws on hand and computes two 25-piece packs. The film uses the exact assemblies and the saved order quantities.

## 30 · Structural analysis on checked CAD

[Watch the 26-second replay](../examples/milestones/30-structural.mp4) · [Download STEP, meshes and solver results](../examples/cantilever-analysis.zip) · [Analysis workflow](structural-analysis.md)

A 6 mm cantilever arm exceeds its 0.30 mm displacement limit under an 80 N tip load. Changing the solid to 12 mm reduces peak displacement from 1.207 mm to 0.153 mm under the same load. The replay shows the actual authored geometry and solver fields.

## 31 · Material tradeoff and exact assembly mass

[Watch the 26-second replay](../examples/milestones/31-materials.mp4) · [Download STEP, editable project and mass evidence](../examples/inspection-fixture-materials.zip) · [Materials workflow](materials-and-mass.md)

Outpace builds an inspection fixture with one plate and two matching risers. The 304 stainless version weighs 126.8 g against a 115 g target. Swapping the risers to 6061-T6 reduces the modeled mass to 104.3 g. The replay marks the solved center of gravity on the real geometry for each revision.

## 32 · Checked shop packet and signed review

[Watch the 27-second replay](../examples/milestones/32-shop-release.mp4) · [Download the released fixture package](../examples/optical-fixture-shop-release.zip) · [Shop release workflow](shop-release.md)

A 5 mm base fails the 6 mm drawing requirement. Outpace rebuilds the plate and riser placements, regenerates the drawing and purchasing files, and publishes the corrected packet for shop review after checking the demonstration signature.

## 33 · KiCad connector move and enclosure fit

[Watch the 27-second replay](../examples/milestones/33-eda-fit.mp4) · [Download PCB, STEP and fit evidence](../examples/sensor-interface-eda.zip) · [KiCad workflow](eda-fit.md)

J1 moves 10 mm on the routed sensor board, carrying both attached trace ends. The new connector position conflicts with the old wall. Outpace moves the enclosure opening, checks the connector, plug approach and mount again, and exports the corrected assembly and revised board files.

## 34 · Harness routing and DC analysis

[Watch the 28-second replay](../examples/milestones/34-harness.mp4) · [Download STEP, cut list and SPICE](../examples/sensor-harness.zip) · [Harness workflow](harness-routing.md)

The direct sensor cable hits the installed guard. A tight detour clears the guard but fails the stated bend radius. The passing route has 4 mm bends and 1.50 mm nearest modeled clearance. The exact harness shapes, pin mapping and ngspice reference case are part of the replay.

## 45 · Mac offline project qualification

[Watch the 26-second replay](../examples/milestones/45-mac-pilot.mp4) · [Editable fixture and checked STEP](../examples/mac-pilot.zip) · [Qualification and replay commands](mac-qualification.md)

A two-plate fixture begins in an empty workspace. An 80 mm width introduces interference, and a 60 mm repair reopens with 15 mm of STEP clearance. The app commits the signed repair after the engine restarts and restores the original archived revision in a separate offline workspace.

## 46 · Named configurations and driven plate dimensions

[Watch the 26-second replay](../examples/milestones/46-configurations.mp4) · [Editable project and three STEP assemblies](../examples/configuration-fixture.zip) · [Workflow](project-setup.md#bind-dimensions-and-compare-configurations)

One dimension drives both plate outlines. A 2-inch stock option leaves 24.2 mm clearance, and the wider 80 mm option interferes. The accepted 60 mm variant returns both valid plates and 15 mm clearance after the project is archived and restored.

## 47 · Mechanical CAD qualification corpus

[Watch the 31-second replay](../examples/milestones/47-mechanical-gate.mp4) · [Download the checked CAD suite](../examples/mechanical-cad-suite.zip) · [Qualification and replay commands](mechanical-gate.md)

The replay follows an enclosure, two display mounts, a precision fixture and a cargo robot. The probe guide clashes with its seat and is repaired. The FRC edit applies 291 coordinated changes in one preview. The five final assemblies reopen with 237 placed solids.

## 48 · Synchronized sensor board, enclosure and cable

[Watch the 31-second replay](../examples/milestones/48-electromechanical.mp4) · [Download the checked sensor module](../examples/electromechanical-fixture.zip) · [Qualification and replay commands](electromechanical.md)

Moving J1 by 10 mm introduces a wall collision. The linked opening and bracket shift with the connector. A cable detour clears the bracket, and the approved package carries the revised board, STEP, cut data, KiCad fabrication files and a checked harness circuit.

## 49 · Heat flow through exact CAD

[Watch the 31-second replay](../examples/milestones/49-thermal.mp4) · [Download the CAD and solver fields](../examples/heat-spreader-analysis.zip) · [Verification cases and replay](thermal-analysis.md)

Outpace draws and extrudes an 8 mm heat spreader. At 1 W it reaches 47.08 °C, exceeding the 40 °C limit. The model is edited to 16 mm and solves at 33.54 °C under the same conditions. The colors come from the computed temperature fields. A second case verifies internal heat generation against the analytical profile.

## 50 · Metal comparison and three exact display stands

[Watch the 32-second replay](../examples/milestones/50-design-search-metal.mp4) · [Download editable projects, STEP and evidence](../examples/display-pareto-study.zip) · [Design search and benchmark](design-search.md#cpu-and-metal-comparison)

CPU and Metal produce the same frontier and shortlist from 10,944 designs. Outpace builds bridge, round and panel stands, then finds a taller support after the laptop height increases by 20 mm. The accepted 190 mm stand keeps 15.64 mm of modeled clearance.

## 51 · Four bends and a checked flat blank

[Watch the 32-second replay](../examples/milestones/51-sheet-fold.mp4) · [Download the editable project, STEP, DXF, bend table and drawing](../examples/sheet-fold-guard.zip) · [Modeling and verification](sheet-fold.md)

The guard clashes with the component envelope. Increasing both side flanges by 5 mm restores 3.00 mm of clearance. The accepted blank has a 146.808 mm flat length, four signed bend lines and six cut holes.

## 52 · Installable Mac pilot 0.19.0

[Download the Mac release](mac-0.19.md) · [Watch the 31-second replay](../examples/milestones/52-mac-release.mp4) · [Signed distribution record](../examples/mac-0.19.0-release.json)

The packaged app recovers a blocked fixture edit offline, exports checked STEP and runs its bundled thermal solver. Finder opens an editable four-bend guard. The same app also exercises exact CPU and Metal design search and the private HTTPS connector.
