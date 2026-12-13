# Roadmap to primary CAD use

McCAD should take a project from a brief or imported model to editable solid geometry, checked assemblies, purchasing and shop files. A user can drive that work from the Mac app or an external agent. The API and MCP server use the same engine, and each accepted change becomes a revision the user can reopen, share and export.

Use the [full MCP hook inventory](mcp-hooks.md) to scope implementation and [in-app chat and subscriptions](chat-providers.md) for provider work. The [32-task Mixtape backlog](mixtape-backlog.md) remains an FRC qualification benchmark. The product milestones also require independent non-FRC projects.

## Starting point

The 0.16 engine covers bounded synthesis, revisioned modeling, signed artifacts, imported assembly edits, STEP readback and selected engineering checks. The Mac pilot adds a local viewer with model selection, move previews, an issue inspector, a feature list, a purchasing list and an external agent connection. The [Mac pilot](mac-app.md), [STEP edit workflow](assembly-edit.md) and [robot trial](robot-trial.md) show the shipped paths. Generic constraint solving, release-quality drawings, sharing roles and live subscription qualification are open work.

The [first M1 pass](first-part.md) solves anchored rectangle and circle dimensions, produces exact STEP and viewer models for signed previews, diagnoses interference, and applies one reviewed option against its pinned base. The [file exchange pass](assembly-edit.md) adds resumable STEP, IGES and BREP uploads, source unit evidence, and checked AP242 export of imported assemblies. [CAD Chat](mac-app.md#work-in-cad-chat) adds streaming local chat, model options and in-app approval. The [ChatGPT plan pilot](chat-providers.md) adds private opt-in browser sign-in and streamed CAD tools with controlled test coverage. The [line-and-arc sketch pass](constrained-sketch.md) adds named geometric relations, exact arc extrusions and direct Mac inspector edits through signed previews. The [feature stack pass](feature-stack.md) adds ordered edits, suppression, rectangular bore patterns, counterbores and guarded corner treatments. The [portable project pass](portable-projects.md) adds pinned native archives, design intent, history browsing, and editable restores or clones. The [branch and merge pass](branch-merge.md) adds offline branch exchange, two-parent revisions, exact merge previews and restored content as a new revision. The [native mate pass](native-mates.md) adds named part connectors, five joint types, nested placement, exact pair clearance and direct Mac joint edits. The [native motion pass](native-motion.md) checks continuous coordinated mate travel, exports exact witness and end STEP, and plays the solved frames in the Mac inspector. The [shop drawing pass](shop-drawings.md) adds native and exchange STEP-backed vector sheets, dimension checks and verified section DXFs. The [bolted joint pass](bolted-joints.md) checks fit, declared capacities and missing or loose fasteners against native or checked exchange geometry. The [purchasing pass](vendor-bom.md) locks make/buy assignments, generates exact BOMs and pack-rounded worksheets, and reports changes between accepted revisions. Live plan verification, shared permissions, closed-loop assembly constraints, nonlinear sketches, arbitrary topology references, shells and geometry repair remain open.

## Milestones

| ID | Milestone | What a user can do at exit |
|---|---|---|
| M1 | Brief to edited part | Start with a blank project, create a constrained part, fix a flagged problem, compare alternatives and export the same accepted revision as native source and STEP. Do it through the Mac viewer and an external agent. Pilot the same flow in the app's chat pane. |
| M2 | Mechanical CAD replacement | Design or import a multi-part assembly, change features and mates, verify fits and loads, prepare drawings and BOMs, and export a checked shop packet from one revision. This is the first primary-CAD release gate. |
| M3 | Electromechanical design and simulation | Work from a board or machine brief through mechanical fit, circuit design, harnesses and validated simulation. Regenerate the mechanical and electronic deliverables after a connector or mounting change. |
| M4 | Team workflows and design search | Share the same revision with collaborators, review and merge edits, run hundreds of alternatives across workers and retain enough evidence to repeat the trade study. |

All unchecked work below has gaps. The first mechanical release targets Apple silicon Mac, the headless service and mechanical parts and assemblies that fit the published release profiles. Publish the ECAD and team profiles when they clear their own gates.

## Product backlog

### Project model, interoperability and editing

| ID | Target | Open work and acceptance |
|---|---|---|
| CAD-01 | M1 | Create, reopen, archive and clone a portable project. Store intent, requirements, dimensions with units, custom properties, materials, interfaces, configurations and coordinates. Recover an interrupted edit or migrate an old project while preserving its history. |
| CAD-02 | M1 | Bring STEP, IGES and BREP ingest into the common API with retained source bytes, unit and placement checks, instance identity, healing and a repair report. Add an independent STEP AP242 readback that compares named occurrences, transforms, validity, volume and key dimensions. |
| CAD-03 | M1 | Support sketch lines, arcs, circles, construction geometry and projected references, with dimensional and geometric constraints and named parameters. Report degrees of freedom, inconsistent constraints and the edits that resolve them. Rebuild an existing part when a sketch dimension changes. |
| CAD-04 | M1 | Model ordered extrudes, cuts, bores, counterbores, patterns, rounds, chamfers, mirrors and shells. Make features editable, suppressible and reorderable with dependency validation. Track face/edge references through rebuilds and require explicit remapping when identity is ambiguous. |
| CAD-05 | M2 | Add common revolved, swept and lofted shapes, draft, tap callouts, surface trim and stitch, multi-body operations and sheet-metal flat patterns with bend rules. Exercise cast, bent, machined, routed and printed parts against independent checks. |
| CAD-06 | M2 | Edit imported solids through face moves, cuts, hole/fillet recognition and explicit replacement. Preserve unknown imported geometry, provenance and edits through re-export. Publish format/version/loss coverage for mesh, DXF and native translators as each is qualified. |
| CAD-07 | M2 | Assemble nested reusable parts with mate connectors, fixed, planar, concentric, hinge, slider and joint-limit constraints. Measure transforms, fit and remaining motion, including within subassemblies and variants. Model manufacturing and service configuration separately where needed. |
| CAD-08 | M2 | Check exact interference, pairwise distance, installation and tooling envelopes, ordered assembly and cable paths. Add worst-case and specified statistical tolerance stacks and continuous sweeps for common multi-joint mechanisms. Make each result selectable in the display. |
| CAD-09 | M2 | Support revision history, branches, compare, undo/redo by restoring content as a revision and three-way merge of disjoint changes. Concurrent writes return structured conflict information. Add design diffs for requirements, geometry, features and BOM. |

### Mac app and agent workflow

| ID | Target | Open work and acceptance |
|---|---|---|
| APP-01 | M1 | Add a chat pane and provider adapter lifecycle. Send a prompt with the selected project, base revision and explicit selection. Stream the answer, tool progress and proposals. Cancel a turn, reopen the session and keep access to CAD if a provider is unavailable. [Provider plan](chat-providers.md) |
| APP-02 | M1 | Make orbit, pan, fit, view presets, wireframe, show/hide, isolate, section and dimension inspection usable from keyboard and mouse. Support face, edge, feature and occurrence picks and share stable references with the agent. |
| APP-03 | M1 | Display actual model alternatives with the same camera, constraints, metrics and changed parts. Open a structured issue to select the affected geometry, explain the check and preview a repair. Commit or discard and show what exact geometry changed. |
| APP-04 | M2 | Add dimension and constraint fields, direct manipulation with snapping and explicit edit acceptance, a feature tree with dependency errors, filterable check lists and linked feature/part/BOM drill-down. Use the same commands and history from chat and the viewport. |
| APP-05 | M2 | Run a signed and notarized desktop release across supported Macs. Check launch, updates, migration, restore, offline access, crash recovery, performance, accessibility, keyboard navigation and reduced-motion behavior. Publish client compatibility for stdio and the secured remote path as each ships. |

### Engineering and release

| ID | Target | Open work and acceptance |
|---|---|---|
| ENG-01 | M2 | Maintain sourced, versioned material and stock properties with units, uncertainty and process assumptions. Compute mass, center of gravity and inertia from density and exact solids. Flag missing density, overweight configurations and uncharacterized stock. |
| ENG-02 | M2 | Evaluate fasteners and joints for shear, tensile load, bearing, pullout, thread engagement, slip, clamp force and tool access. Compare bolt grade, screw size, spacing, torque assumptions and missing/loose fastener cases. Report demand, capacity, governing failure mode and source per joint. |
| ENG-03 | M2 | Run basic structural cases from native CAD and imported STEP. Preserve mesh, load coordinates, supports, contacts, solver settings, convergence and stress/displacement results. Reopen results on the affected geometry. Use rated material data and analytic or published benchmark checks for the supported load cases. |
| ENG-04 | M3 | Extend result adapters to modal, fatigue, buckling, contact, heat transfer, multibody and electrical simulation. Produce portable models and replayable cases with named inputs, assumptions, sensitivities and an evidence level. Attach independent or measured results where the release profile requires them. |
| BUY-01 | M2 | Build a supplier adapter for permissioned McMaster-Carr access and add WCP, electronics distributors and user imports by need. Resolve part numbers, equivalent interfaces and permitted CAD with hashes, license terms, stock, quote age, pack size and landed price. Prove the offline BOM path when credentials or quotes are missing. |
| BUY-02 | M2 | Generate part, assembly, cut, make/buy and purchasing lists from the accepted revision. Carry quantities, revisions, alternates, verified fit, cost and lead time. Flag discrepancies between geometry, stock, BOM and drawing quantities. Export order lists for review. |
| REL-01 | M2 | Generate dimensioned orthographic, ISO, section, detail and assembly drawings. Support datums, GD&T, tolerance classes, threads, bend notes, materials, finishes, title blocks and revision notes. Verify drawing values against the source geometry and record unmapped dimensions. |
| REL-02 | M2 | Export whole-assembly and per-part STEP, review GLB, native editable project, PDF, machining DXF, cut list and inspection plan as one manifest. Include origin, units, links, hashes and readiness. Validate profile-specific router, mill and lathe handoff before marking it shop-ready. |
| REL-03 | M4 | Add stock, setup, fixturing and toolpath simulation for supported CAM profiles. Check collisions, travel, tool and machine limits before a user can authorize a specific machine postprocessor output. Independent review and a signed approval bind to the exact artifact. |
| REL-04 | M2 | Run preflight for each requested release profile. Require resolved geometry, verified exports, approved and traceable exceptions and recorded authorization. Evidence from numerical checks, physical tests and vendor data has distinct requirements. An engineering reviewer can open, challenge and sign off a specific evidence set. |

### Electronics, search and teams

| ID | Target | Open work and acceptance |
|---|---|---|
| EDA-01 | M3 | Create or import versioned KiCad schematics and PCB layouts, netlists, libraries and board constraints. Bind parts, pinouts, footprints and 3D bodies. Validate ERC/DRC, pin mapping, board outlines and electrical/mechanical identities before release. |
| EDA-02 | M3 | Generate and revise placement, clearance, connector access, routing rules, wires and harness geometry with pin, gauge, bend and termination data. Produce SPICE inputs, board STEP, Gerber/drill, pick-and-place, schematic drawings and electrical BOM from the same configuration. |
| OPT-01 | M4 | Generate distinct architectures and parameter choices under hard constraints. Rank feasible designs by cost, mass, stiffness, reliability, fabrication time and other defined objectives. Compare 256 unique candidates with duplicate elimination and a fixed-budget baseline on held-out briefs. Retain failure reasons and seeds. |
| OPT-02 | M4 | Run a durable queue on local CPU and optional Metal, CUDA or remote workers where benchmarked. Use GPU screening and meshing when suitable and exact geometry checks on finalists. Measure worker cost, failure recovery and parity before enabling each backend. Preserve execution limits, per-user quotas and cancellation. |
| TEAM-01 | M4 | Share a project with viewer, editor and release approver roles. Support comments pinned to geometry/revisions, read-only links, offline exports and concurrent edits. Audit invite, access, revoke, download and approval events with scoped project and artifact authorization. |
| TEAM-02 | M4 | Provide a local-first install and an optional private team service with HTTPS, identity, access controls, retention, logs and backup/restore. Separate compute from project storage for larger jobs. Publish a migration and an export path that works if the service is offline. |

## Release acceptance

- **M1 pilot.** From an empty workspace, create a constrained non-FRC bracket or fixture, show sketch and solid stages, introduce and fix a clash, compare two real options, change a dimension by selecting its feature, and reopen the accepted STEP in a second CAD tool. Reopen the project after quitting the app. Run the same design workflow with an external MCP client. Exercise one eligible in-app provider with a disposable project before calling chat live.
- **M2 primary-CAD gate.** Run at least 30 redistributable parts and five assemblies across three non-FRC briefs and an FRC benchmark, including an enclosure, display mount and precision fixture. Exercise at least 50 feature and assembly changes. Require every unsupported operation and ambiguous reference to be surfaced, every requested release file to open in a second appropriate tool and every injected fit, tolerance, stock and revision error to appear in the right inspection view.
- **M3 electromechanical gate.** Move a connector and regenerate the board, enclosure opening, bracket, harness, electrical/manufacturing files and linked simulation. Inject a mirrored footprint, swapped pin and trapped cable. Check a published reference circuit and mechanical/thermal solver benchmark. Keep physical tests linked to the supported case where required.
- **M4 team and search gate.** Recover a failed worker, reject an over-budget run, compare exact finalists with the baseline, and replay a search from pinned inputs. Test concurrent edits, revoked access, cross-project artifact reads, restore and the same shared revision on two separate Macs.
- **Product adoption.** Before promoting a profile as a primary CAD workflow, independent users complete a new design, a supplier or dimension change, and shop handoff using McCAD for authoring. Log every step requiring another authoring tool. Readback tools, reference simulations and published fixtures support software qualification without requiring measurements from the existing robot.
- **Milestone videos.** Publish a short [model-backed film](milestones.md) for each gate showing the brief, sketches or source geometry, exact solids, a diagnosed issue, the change, final checks and exported files. Link the replayable input and the signed model evidence.
