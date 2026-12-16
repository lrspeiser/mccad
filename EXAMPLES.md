# Outpace example library

[Download Outpace and start a project](README.md) · [Mac guide](docs/mac-app.md) · [Developer setup](#run-locally)

These examples span several releases. Each replay or dataset shows a specific build, geometry, inputs and assumptions. Check the linked guide for the required software and any vendor assets.

## Drawing and 3D CAD

[Edit three linked views and a centered bore](examples/milestones/94-linked-dimensions.mp4) · [Reopen a STEP and retrieve its markup](examples/milestones/95-step-and-mcp.mp4) · [Run the MCP example](docs/sketch-chat.md#build-and-edit-locally) · [First saved STEP](examples/sketch-chat/constraint-resized.step) · [Final STEP](examples/sketch-chat/constraint-finish.step)

## Sketch & Chat

[Draw on three linked views and revise the hole](examples/milestones/92-whiteboard.mp4) · [Replay through MCP](docs/sketch-chat.md) · [Original STEP](examples/sketch-chat/whiteboard-before.step) · [Revised STEP](examples/sketch-chat/whiteboard-after.step)

[Build a stepped part from three outlines](examples/milestones/93-three-view-step.mp4) · [Run the local MCP example](docs/sketch-chat.md#rebuild-the-three-view-bench-stop-without-chat) · [Open the part](examples/sketch-chat/bench-stop.step)

## Video tracking and CAD diagnosis

**Investigate a feed interruption.** [Compare continuous drive with a pause](examples/milestones/88-drive-interruptions.mp4), [screen new guides against installed CAD](examples/milestones/89-guide-clearance.mp4) and [replay a failure at smaller time steps](docs/roller-recovery.md).

**Check an installed roller bank.** [Measure the STEP surfaces](examples/milestones/86-roller-survey.mp4), [compare guide options](examples/milestones/87-roller-table.mp4) and [reproduce the study through MCP](docs/roller-bank.md).

[83 · Multi-camera recovery](examples/milestones/83-stereo-recovery.mp4) · [84 · Stacked loads](examples/milestones/84-spatial-transfer.mp4) · [85 · Drive controls](examples/milestones/85-roller-controls.mp4) · [Run the two synthetic product studies](docs/spatial-contact.md)

[80 · Two linked parts](examples/milestones/80-registered-links.mp4) · [81 · Logger alignment](examples/milestones/81-telemetry.mp4) · [82 · Lid guide trials](examples/milestones/82-guide-trials.mp4) · [STEP and log archive](examples/prototype-linkage.zip) · [Try your own product](docs/prototype-studies.md)

[79 · Machine slide before and after](examples/milestones/79-video-tracking.mp4) · [Clips, STEP and measured traces](examples/video-carriage.zip) · [Use your own product video](docs/video-tracking.md)

## Pictures and robot comparisons

[Articulated intake study](docs/intake-motion.md) · [Deployment](examples/milestones/75-intake-deployment.mp4) · [Mounted swaps](examples/milestones/76-hybrid-mounts.mp4) · [Handoff](examples/milestones/77-coral-handoff.mp4) · [Mount revision](examples/milestones/78-mount-revision.mp4) · [Ten runs and mount STEPs](examples/intake-motion.zip) · [How to film a test](docs/filming-mechanisms.md)

[Team 971 × Team 2046 · full example and MCP commands](docs/reefscape.md) · [Three-view reconstruction](examples/milestones/70-three-views.mp4) · [Subsystem recognition](examples/milestones/71-robot-recognition.mp4) · [Intake swaps](examples/milestones/72-intake-swaps.mp4) · [Field and fatigue](examples/milestones/73-field-and-fatigue.mp4) · [Why pickup stops matter](examples/milestones/74-pickup-stops.mp4) · [Results and CSV](examples/reefscape-study.zip) · [Editable three-view examples](examples/three-views.zip)

[Setup, assumptions and MCP commands](docs/vision-and-robots.md) · [Download CAD, drawings and simulation records](examples/vision-and-robots.zip)

| Milestone | What to look for |
|---|---|
| [67 · Photo and drawing to CAD](examples/milestones/67-photo-to-cad.mp4) | A public-domain wrench photo, a misplaced opening, a corrected plate and a revolved handle. |
| [68 · Compare four robot assemblies](examples/milestones/68-robot-hybrids.mp4) | The compact base gains a raised deck. Inspect the rejected combinations and the sensitivity of the predicted sprint. |
| [69 · Two views of a bracket](examples/milestones/69-two-view-bracket.mp4) | The top view misses a displaced transverse bore. A second reference blocks the incorrect solid. |

## Checks that follow a design

[Five videos and MCP replays](docs/validation-cycle.md) · [Download two editable projects, 300 placement trials and machining evidence](examples/validation-review.zip)

Try the [cable collision](examples/milestones/63-branch-travel.mp4) and the [revised machining plan](examples/milestones/66-machining-replay.mp4). Each includes a rejected design and the correction.

## Engineering changes

[Seven videos and MCP replays](docs/engineering-cycle.md) · [Download all 300 tray assemblies, drawings, board data and joint reviews](examples/engineering-review.zip)

## Search across hundreds of alternatives

[Watch two fixtures collide and separate](examples/milestones/54-fixture-study.mp4) · [Download 640 assemblies with checks](examples/fixture-study-640.zip) · [Run the same study](docs/agent-studies.md)

[Watch the stand assemble](examples/milestones/53-stand-study.mp4) · [Download 972 stand assemblies, comparison CSV and sample DXFs](examples/stand-study-972.zip)

## Explore the Mac viewer and the CAD engine

**Editable sketches** support named dimensions, straight edges and circular arcs. Edit a dimension in the Mac feature inspector or through MCP, review an exact rebuild and apply the passing option. [Watch the arc-guide fixture](examples/milestones/21-constrained-sketch.mp4) · [Download the fixture](examples/arc-guide-fixture.zip)

**Feature stacks** capture the order of bores, counterbores and corner treatments. Suppress or reorder a step and review the rebuilt part before applying it. [Watch the counterbore fixture](examples/milestones/22-feature-stack.mp4) · [Open the guide](docs/feature-stack.md)

**Portable projects** carry editable source, design intent and revision history in a .mccad file. Save one from the Mac viewer or MCP and continue editing after opening it in another workspace. [Watch the handoff](examples/milestones/23-portable-project.mp4) · [Open the example project](examples/sensor-fixture.mccad)

**Branch and merge** combines independent edits from separate workspaces. Review field conflicts and exact fit before applying the merge. [Watch the merge replay](examples/milestones/24-branch-merge.mp4) · [Branch and merge guide](docs/branch-merge.md)

**Side-by-side review** presents two signed designs with one camera, compares mass and occurrence changes, and jumps to the geometry behind an issue. [Watch the fixture comparison](examples/milestones/39-viewer-comparison.mp4) · [Download the competing STEP models](examples/viewer-comparison-fixture.zip) · [Viewer workflow](docs/viewer-comparison.md)

**Start from empty** gives an agent a blank project, versioned requirements, and signed previews for accepting changes. The replay revises a service-gap requirement, creates its first solids, improves the fit and checks the exported STEP. [Watch the blank-to-STEP replay](examples/milestones/40-project-setup.mp4) · [Download the example STEP files and native history](examples/project-setup-fixture.zip) · [Project setup](docs/project-setup.md)

**Repair imported STEP** closes small seams and repairs supported solids within a declared tolerance. The fixture repair keeps both collar placements and finishes and verifies the result in Gmsh. [Watch the seam repair](examples/milestones/41-cad-heal.mp4) · [Download both STEP files](examples/cad-heal-fixture.zip) · [Repair workflow](docs/cad-healing.md)

**Review engineering evidence** ties STEP inspections, measured data, vendor records and solved cases to a CAD revision and its signed shop packet. [Watch the fixture evidence replay](examples/milestones/42-engineering-evidence.mp4) · [Download the reviewed fixture packet](examples/fixture-evidence-release.zip) · [Evidence workflow](docs/engineering-evidence.md)

**Simulate a milling job** checks stock, workholding and three-axis motion against a pinned CAD target and signs the exact LinuxCNC post. [Watch the fixture CAM replay](examples/milestones/43-cam-fixture.mp4) · [Download the STEP and CAM package](examples/cam-fixture.zip) · [CAM workflow](docs/cam.md)

**Model formed parts** builds revolved, swept, lofted, drafted and bent solids with editable dimensions and a checked flat DXF for a single bend. [Watch the probe-seat fixture](examples/milestones/44-formed-fixture.mp4) · [Download STEP, DXF and the editable project](examples/formed-fixture.zip) · [Formed features](docs/formed-features.md)

**Tolerance stacks** propagate documented manufacturing variation through revision-pinned dimensions, explain the dominant contributors, and present worst-case and statistical fit results in Outpace. [Watch nominal fit fail at a tolerance corner](examples/milestones/38-tolerance.mp4) · [Download the STEP and corner evidence](examples/tolerance-fixture.zip) · [Tolerance workflow](docs/tolerance.md)

**Exact geometry measurements** resolve holes, surfaces and design datums from checked solids, measure clearance and alignment, and carry stable geometry references through edits. [Watch the fixture measurement](examples/milestones/37-metrology.mp4) · [Download the STEP and evidence](examples/metrology-fixture.zip) · [Geometry review workflow](docs/metrology.md)

**Private team review** gives collaborators scoped access to the same revision, records review comments and approvals, rejects stale changes, and checks out an editable offline copy. [Watch the shared fixture](examples/milestones/36-team-review.mp4) · [Download the STEP and project](examples/team-review-fixture.zip) · [Team setup](docs/team-review.md)

**Parallel design studies** screen hundreds of candidates, build several exact CAD options at once and record failure reasons before you choose a revision. [Watch the support study](examples/milestones/35-design-search.mp4) · [Download the STEP and evidence](examples/support-design-search.zip) · [Design study workflow](docs/design-search.md)

**Harness routing and DC analysis** compares swept cable options on a checked KiCad and CAD assembly, exports a linked cut list, and verifies passive voltage drop with ngspice. [Watch the harness repair](examples/milestones/34-harness.mp4) · [Harness workflow](docs/harness-routing.md)

**KiCad-to-mechanical fit** moves a routed connector, checks its body and plug access against the enclosure, and exports the revised board and STEP. [Watch the connector repair](examples/milestones/33-eda-fit.mp4) · [Electromechanical workflow](docs/eda-fit.md)

**Shop-review packages** bind checked STEP, drawings, BOM and inspection plans to an accepted revision. Preflight stops a failed dimension, and a scoped reviewer signature authorizes a local ZIP. [Watch the release replay](examples/milestones/32-shop-release.mp4) · [Shop review workflow](docs/shop-release.md)

**Sourced materials and mass** attach versioned material properties to CAD revisions, measure the assembly center of gravity and inertia, and check the weight budget. [Watch the material tradeoff](examples/milestones/31-materials.mp4) · [Materials and mass workflow](docs/materials-and-mass.md)

**Static structural analysis** places supports and loads on a checked solid, compares two meshes, and opens stress and displacement fields on the model. [Watch the cantilever replay](examples/milestones/30-structural.mp4) · [Analysis workflow](docs/structural-analysis.md)

**Revision-pinned purchasing** rolls actual CAD occurrences into make/buy lists, flags stale part bindings, and computes vendor pack quantities against stock on hand. [Watch the purchasing replay](examples/milestones/29-vendor-bom.mp4) · [BOM and catalog workflow](docs/vendor-bom.md)

**Static fastener checks** measure bolted joint fit on the checked CAD and compare intact, missing-bolt and reduced-clamp cases. [Watch the fixture replay](examples/milestones/28-bolt-joint.mp4) · [Joint check workflow](docs/bolted-joints.md)

**STEP-backed shop drawings** derive assembly and part views, dimensions, circular opening coordinates and section DXF from a pinned CAD revision. [Watch the drawing replay](examples/milestones/27-shop-drawing.mp4) · [Drawing workflow](docs/shop-drawings.md)

**Continuous native motion** checks coordinated mate travel through nested parts, finds clearance violations between poses and exports the exact witness and end STEP. Scrub solved frames in the Mac viewer. [Watch the sensor guard motion replay](examples/milestones/26-native-motion.mp4) · [Motion tools](docs/native-motion.md)

**Native assembly mates** place parts from explicit connectors. Edit joint coordinates in the Mac inspector or via MCP and check exact clearances before applying the pose. [Watch the sensor guard replay](examples/milestones/25-native-mates.mp4) · [Mate workflow](docs/native-mates.md)

## Roadmap to primary CAD use

Track the work from blank project and editable sketches through verified assemblies, drawings, sourcing, simulations and team review. [Product roadmap and release gates](docs/roadmap.md) · [MCP hook inventory](docs/mcp-hooks.md) · [In-app chat and subscription plan](docs/chat-providers.md)

**Mac app pilot.** Download the notarized Apple silicon app with its bundled viewer, CAD engine, Metal screening and MCP connector. [Install and qualification](docs/mac-0.19.md)

The first implementation pass builds an optical locator from dimensioned sketches, detects a real fit conflict and compares two repairs before committing a revision. [Watch the 19-second CAD replay](examples/milestones/18-first-part.mp4) · [Get the STEP and editable source](examples/first-part.zip) · [Run the workflow](docs/first-part.md)

## Design and revise a robot from scratch

Give your agent a payload, footprint, height and load requirements. Outpace compares fitted WCP X2 chassis and payload platforms, then returns a revision with review GLB, STEP, drawings, vendor BOM and evidence. Open the 3D model and ask the agent to change the requirements. Both revisions stay available. [Try the robot brief](docs/robot-trial.md) · [Local and team use](docs/using-mccad.md)

## Qualify a CAD prototype

[Watch the digital validation film](examples/milestones/16-digital-validation.mp4) · [Digital validation](docs/mixtape-digital.md) · [Engineering evidence](docs/mixtape-qualification.md) · [32-task status](docs/mixtape-status.md)

Outpace now reports inherited shape defects, matches imported revisions, queues cancellable assembly edits, and publishes simulated contact traces and evidence-gated release decisions. Mixtape's revised feed cassette passes nominal and take-up endpoint fit checks. The tolerance stack and physical testing remain open.

## Edit imported assemblies

[Watch the non-robot fixture edit](examples/milestones/14-assembly-edit.mp4) · [STEP readback film](examples/milestones/13-step-readback.mp4) · [API and MCP guide](docs/assembly-edit.md)

Install STEP, IGES or BREP geometry. Select parts or groups, move them, suppress them, insert parts from other files and replace parts at their installed poses. Preview changes and check for solid interference. Publish a verified STEP, GLB and an immutable revision.

The exchange demo uploads an inch-based STEP fixture and two donors through MCP, edits the nested assembly, and reopens its AP242 export with ten solids. [Watch the replay](examples/milestones/19-cad-exchange.mp4) · [Download the source and edited CAD](examples/cad-exchange.zip)

## Import a complete machine and try a redesign

[Watch the 28-second assembly](examples/milestones/12-mixtape.mp4) · [Run the study](docs/mixtape.md) · [32 engineering tasks](docs/mixtape-backlog.md) · [CSV](examples/mixtape/results/backlog.csv)

Outpace imported 2,110 body placements from Team 971’s Mixtape. The new `assembly_review` MCP tool returns placed geometry, audit results and artifact handles. A source-specific change replaces one turret with a two-ball tray and a transverse belt. The modified STEP reopens with 1,495 solids. The [corrected readback](docs/step-readback.md) found zero new STEP validity failures. The design remains under review for inherited geometry errors and the unverified roller handoff.

![Original Team 971 assembly and single-turret proposal](examples/mixtape/results/comparison.png)

## Build the swerve base with controls and bumpers

**[Watch the 33-second assembly](examples/milestones/11-outfit.mp4)** · [Shop drawings](examples/outfit/results/shop.pdf) · [Buy list](examples/outfit/results/buy.csv) · [Wiring](examples/outfit/results/wiring.csv) · [Download fitted frame and DXFs](examples/outfit/results/wcp-x2-fitted-frame.zip) · [Generate full STEP](docs/outfit.md)

The [fitted brief](examples/outfit/drive.json) adds a removable aluminum belly pan, two braces, a restrained battery, Systemcore and power hub mounts, two elevated control decks and four removable bumpers. At 15 seconds the film shows the original interference between straps and braces. The correction leaves 28.4 mm at each crossing. Use the revised two-face drilling patterns for this build.

![Fitted drive with raised controls, strapped battery, four X2 modules and red bumpers](examples/outfit/results/assembled.png)

## Build just the WCP X2 frame

**[Watch the 16-second assembly](examples/milestones/10-swerve.mp4)** · [Shop drawings](examples/swerve/results/shop.pdf) · [Parts to buy](examples/swerve/results/buy.csv) · [Frame STEP and DXFs](examples/swerve/results/wcp-x2-frame.zip) · [Generate the full drivetrain](docs/swerve.md)

Send the [drive brief](examples/swerve/drive.json) to the same MCP server. Outpace sizes a 27 × 27 in frame, drills four tubes, cuts four gussets and aligns 40 mounting screws to four WCP X2 modules. The detailed build uses the supplier STEP locally and reopens 408 solids. The included frame package works offline. The drive still needs a control system and physical validation.

![Four WCP X2 modules under an aluminum frame with custom corner gussets](examples/swerve/results/assembled.png)

## Design for a failed connection

**[Watch the 37-second assembly and redesign](examples/milestones/09-service.mp4)** · [Engineering study](docs/service.md) · [57-part STEP package](examples/service/results/robot.zip) · [Vendor packs](examples/service/results/robot-buy.csv) · [Lab stage](examples/service/results/lab.zip)

An agent asks for a mounted instrument that stays within a 0.25 mm bending limit after losing any one connection. Outpace screens 60,480 combinations and builds three finalists. Four frame bolts allow 0.333 mm of bending in the worst modeled case. Six reduce it to 0.126 mm for 6.17 g more mass. Outpace updates the panel, both backing strips, the fastener stacks and the purchase quantities. Reducing the assumed retained clamp force from 35 to 10 N per frame bolt triggers a [second redesign with eight bolts](examples/service/results/clamp.zip). The study uses illustrative static loads and assumes rigid host support.

[Request](examples/service/robot.json) · [Faults compared with intact operation](examples/service/results/robot-failure-modes.csv) · [Reaction at each attachment](examples/service/results/robot-joint-loads.csv)

![A robot instrument on two support strips, alongside an exploded view of its circuit housing](examples/service/results/robot-assembly.svg)

## What if a fastener is missing?

**[Watch the 32-second assembly and stress test](examples/milestones/08-splice.mp4)** · [Methods and limits](docs/splice.md) · [Robot panel STEP package](examples/splice/results/robot.zip) · [Buy list](examples/splice/results/robot-buy.csv) · [Duct panel package](examples/splice/results/duct.zip)

For a robot panel, Outpace selected two rivets with all connections intact. Requiring the joint to carry the same loads with any one rivet missing changed the choice to four. A tighter shear target led to wider spacing. In the final model, losing the lower-left rivet raised the peak fastener load from 232 to 421 N under the same force. The agent can also check measured hole positions against the selected assembly. The published measurements are simulated.

![Selected robot panel with four matched holes, two blank sizes and reserved tool space](examples/splice/results/robot-layout.svg)

## Check motion, loads and fasteners

**[Watch the bracket and fasteners](examples/milestones/07-joints.mp4)** · [Strength calculations and limitations](docs/strength.md) · [Four-anchor package](examples/strength/results/loss-4.zip) · [Stand under double payload](examples/strength/results/double.zip)

The same 100 N force puts about 195 N on each mounting screw in one layout and 428 N in another. Outpace checks the plate and each fastener separately, and can release one anchor at a time on both finite-element meshes. A separate display stand study changes the wood thickness from 19 to 22 mm when the sag limit must hold at twice the payload. These calculations predict demand. Actual strength and reliability still require material and joint data.

**[Watch the cover and laptop sweep](examples/milestones/07-motion.mp4)** · [Motion API and evidence](docs/motion.md) · [Cover STEP and simulator](examples/access/results/lab.zip) · [Laptop layout](examples/access/results/laptop-80.zip)

Outpace can select a cover that opens around a rack, or test a hinge or slide on an existing assembly. The rack clears both end poses but collides at 45°. On the display stand, opening an illustrative laptop lid to 115° requires moving the hinge from 50 to 80 mm ahead of the deck on the tested grid. The archive includes three STEP poses, a continuous clearance check and a replayable rigid-body model.

## Generate geometry from loads

Supply anchor locations, force vectors, a region to keep clear and limits on mass, displacement and stress. Outpace searches for load paths and turns them into a new cut profile. It generates STEP and DXF, chooses fasteners and verifies the exported plate on two independent meshes. Tightening the displacement limit from 0.080 to 0.020 mm caused two rejections and a change from a 50.94 g bracket to a 60.43 g one.

**[Watch the geometry and assembly film](examples/milestones/06-topology.mp4)** · [Inspect the solver and its assumptions](docs/topology.md) · [Robot package](examples/topology/results/precision.zip) · [Fixture package](examples/topology/results/lab.zip)

![Two sets of mounting points and loads, their computed material layouts and resulting STEP assemblies](examples/topology/results/comparison.jpg)

## Design a display stand

An agent asks for enough lift to see an upright Studio Display above an open 16-inch laptop. Outpace screens 10,944 combinations, compares the best result for each material and support pattern and generates checked STEP assemblies. The lightest passing stand at the lowest feasible height measures 660 × 200 × 170 mm. Its predicted clearance is 15.64 mm after a 5 mm reserve and deck deflection. The device geometry is approximate.

**[Watch the design review](examples/milestones/05-stand.mp4)** · [All three CAD packages](examples/stand/display-stand.zip) · [Fit assumptions and material data](docs/stand.md) · [Agent request](examples/stand/studio.json)

![Three STEP designs compared by mass, sag and residual gap](examples/stand/results/options.jpg)

## Installed assemblies

**[Watch the 16-second assembly film](examples/milestones/04-installed.mp4)** · [Watch the CAD operations and deliberate fit failure](examples/milestones/04-cad.mp4) · [Inspect the intermediate STEP files](examples/milestones/inspection.zip) · [Reproduce the films](docs/milestones.md)

An agent specifies frame dimensions, cable direction, electrical and cooling requirements, mass and budget. The solver designs one or two enclosed boards, derives the plate, selects attachment hardware and checks the exported assembly. The [installed instrument guide](docs/installed.md) explains both examples and their limits.

![Installed lab instrument with exploded housing and fastener stack](examples/installed/results/lab-assembly.svg)

| Example | Model | Download | Listed materials |
|---|---|---|---|
| [Robot instrument](examples/installed/robot.json) | 31 solids, 119.41 g, one board | [STEP, DXF, PCB, SPICE and evidence](examples/installed/results/robot.zip) | [Three-panel batch](examples/installed/results/robot-buy.csv) |
| [Lab machine](examples/installed/lab.json) | 61 solids, 723.98 g, two boards | [STEP, DXF, PCB, SPICE and evidence](examples/installed/results/lab.zip) | [Four-panel batch](examples/installed/results/lab-buy.csv) |

In both examples, reserving an extra 2 °C for cooling changed the housing and the corresponding holes while retaining the external frame pattern. A 2 mm underside limit left no feasible design. [See the comparison](examples/installed/results/comparison.json). These packages include nominal electronics, sheet stock and modeled joints. They identify unpriced hardware and missing qualification work.

## Component design

**[Start with the synthesis API](docs/synthesis.md)** · [Sample briefs](examples/synthesis/) · [Results](examples/synthesis/results/results.json)

| Design | Downloadable CAD and evidence | Procurement |
|---|---|---|
| FRC control plate | [REV hub plate, STEP and DXF](examples/synthesis/results/robot.zip) | [Five-plate order estimate](examples/synthesis/results/robot-buy.csv) |
| Lab fixture | [Pump, logger and sensor plate](examples/synthesis/results/lab.zip) | [Aluminum stock](examples/synthesis/results/lab-buy.csv) |
| Computing | [Dual Raspberry Pi mount](examples/synthesis/results/compute.zip) | [Plate stock and boards](examples/synthesis/results/compute-buy.csv) |
| Load support | [STEP, load case and two mesh solves](examples/synthesis/results/support.zip) | Synthetic sections |
| Passive enclosure | [14-solid STEP assembly, PCB and SPICE](examples/synthesis/results/housing.zip) | Reference hardware |

The plate files include the custom part, a diagram of device positions, drilled hole coordinates and sheet calculations. The purchase lists cover stock and specifically requested catalog devices. Installation hardware, cables, manufacturing costs and live availability require separate review.

![Generic laboratory mounting plate synthesized from three user-defined interfaces](examples/synthesis/results/lab-layout.svg)

## Start here

| Question | Guide |
|---|---|
| How can an agent create, edit and retrieve a design? | [Installation and revision API](docs/revisions.md) · [Model schema](contracts/model.json) · [Custom part example](examples/block.json) |
| What happened in the enclosure study? | [Geometry, connector edit, cooling assumptions and results](docs/enclosure.md) |
| What should we build from scratch? | [Architecture, design model, agent contracts and file support](docs/architecture.md) |
| Which codebases should we reuse? | [Kernel, solver, language and hardware comparisons with upstream links](docs/foundations.md) |
| How do we explore hundreds of approaches in parallel? | [Search strategy, measured GPU crossover and worker sizing](docs/search.md) |
| How do we evaluate weight, resilience, circuits and simulations? | [Engineering models and raw-file pipeline](docs/engineering.md) |
| How do we integrate McMaster-Carr, DigiKey, Mouser and private inventory? | [Catalog adapters, access constraints, substitutes and cost](docs/catalogs.md) |
| What should we implement first? | [Milestones, first ten tickets and acceptance criteria](docs/roadmap.md) |
| How do I run it? | [Runbook and simulation replay](docs/demo.md) · [OpenAPI 3.1](docs/openapi.json) |

## A simulation can change the decision

For the [support brief](examples/synthesis/support.json), ten of 416 candidates passed the fast calculation. Outpace verified three in parallel from their exported geometry. The lighter two exceeded the 0.075 mm deflection limit in finite element analysis. The 39.69 g section passed at 0.06659 mm. [See all three decisions](docs/synthesis.md#structural-support).

## Instrument enclosure

An agent moves one connector. The wall opening, lid tab, board pads, traces and component geometry follow. The previous revision remains available for comparison. The [enclosure study](docs/enclosure.md) evaluated 512 geometric configurations under different cooling assumptions and built ten 14-solid assemblies.

![Enclosure plan and front reference views](examples/enclosure/reference.svg)

The lightest nominal choice was **46.17 g**. When cooling was 10% weaker, none of the original 256 layouts met the example temperature limit. Taller designs restored feasibility. With a further 1 °C planning margin, the chosen assembly weighed **53.75 g** and had an estimated average surface temperature of **48.72 °C**. This is a simplified convection model with synthetic parts and no hardware qualification.

[Assembly STEP](examples/enclosure/assembly.step) · [Component STEP and STL](examples/enclosure/components.zip) · [KiCad board](examples/enclosure/board.kicad_pcb) · [SPICE deck](examples/enclosure/divider.cir) · [All ten cases](examples/enclosure/cases.zip) · [Comparison](examples/enclosure/comparison.json)

## Carrier experiment

For a 140 mm carrier with a 10 N end load and an 8 g equivalent-static case, which cross section carries a 2 g board with the least mass while meeting deflection, yield and circuit constraints?

![Chart of predicted deflection versus mass for 20 non-dominated designs, with tee, channel and box cross sections](examples/frontier.svg)

The [default study](examples/carrier.json) tested **1,248 designs** across 208 cross sections, two materials and three circuits. Of those, 504 passed the screening limits and 20 offered distinct tradeoffs. The lightest screened combination was a 12.962 g assembly with a tee and a pair of 4.7 kΩ resistors. Its predicted tip deflection was 0.388 mm. A separate 3D elasticity solve from the exported STEP gave 0.393 mm. A nominal ngspice check gave 1.612115 V.

A [second run](examples/verified-front.json) rebuilt all 20 finalists and solved each exported STEP at two mesh sizes. **The 3D solver predicted 1.2% to 8.1% more deflection than the fast model.** All 20 remained under the 0.5 mm limit in the same order. [Download the 20 STEP files with their cases and results](examples/step-cases.zip).

These results cover a finite, synthetic example. The test excludes fasteners, fatigue, impact dynamics and board stiffness. No physical qualification or manufacturing approval is implied.

**Open the sample files** · [Assembly STEP](examples/result/assembly.step) · [Carrier STEP](examples/result/carrier.step) · [BREP](examples/result/carrier.brep) · [STL](examples/result/carrier.stl) · [DXF section](examples/result/profile.dxf) · [KiCad PCB](examples/result/divider.kicad_pcb) · [BOM](examples/result/bom.csv) · [SPICE](examples/result/divider.cir) · [FEA case](examples/result/case.json) · [Results](examples/result/)

## Run locally

Run these commands from the repository root with [uv](https://docs.astral.sh/uv/) and Rust installed. The carrier-only API also runs without Rust.

```sh
uv sync --locked --python 3.11
cargo build --locked --release
uv run --locked python - <<'PY'
from pathlib import Path
from mccad.synthesis import Synthesize, synthesize

brief = Synthesize.model_validate_json(Path("examples/synthesis/lab.json").read_bytes())
result = synthesize(brief)
print(result["outcome"], result["screen"]["screen_passed"])
if result["bundle"]:
    print("out/v2/" + result["bundle"]["run"])
PY
```

Use `design_synthesize` in MCP or `POST /v2/synthesize` in HTTP. See [edit, optimize and retrieve](docs/revisions.md). Launch the [MCP stdio server](mccad/mcp.py) with `uv run --locked python -m mccad.mcp`. For loopback HTTP, set `MCCAD_TOKEN` and run `uv run --locked python -m mccad.http`. See the [carrier runbook](docs/demo.md) for the original study, optional FEA dependencies and replay commands.

## Recommended production architecture

Build the versioned design model, agent operations, dependency tracking and evidence system in Rust. Use isolated C++ Open CASCADE workers for precision geometry, Python for domain tools and optimization, KiCad for electrical interchange and verification, and specialized numerical engines for simulation. Start with CadQuery over OCCT as this prototype does. Port expensive or difficult operations where measurements justify it.

Keep irregular solid operations parallel across CPU workers. Batch suitable scenarios on GPUs. In the [local benchmark](examples/metal-results.json), NumPy won at 1,248 rows. At 319,488 design/load pairs Metal ran the same screening arithmetic about 3.7 times faster than float32 NumPy. This measures the array math only.

The next milestones include sketch and assembly constraints, topology tracking across edits, a qualified component library, full schematic and PCB checks, structural and thermal validation, distributed execution and manufacturing release. The [McMaster-Carr adapter](mccad/mcmaster.py) has mock coverage only. No vendor credentials or proprietary catalog models are included.
