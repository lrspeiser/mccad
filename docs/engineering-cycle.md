# Review a design change from CAD to purchasing

[Download the engineering examples](../examples/engineering-review.zip) · [MCP inventory](mcp-hooks.md) · [OpenAPI](openapi.json) · [Remaining engineering work](primary-cad-gaps.md)

These workflows use the development build of Outpace 0.19.13. The archive contains all 300 tray STEP assemblies, including the failed designs, and a separate folder of five finalists. Start with `milled/frontier/Arcs-X91.step` for the sole layout that clears the additional mating and cutter checks. For the original geometry search start with `ranked/alternatives.csv`. The ID in each row names the STEP and JSON in `ranked/passed` or `ranked/failed`. Compare `tray/original/drawing.pdf` with `tray/revised/drawing.pdf` to see the updated hole table. All examples are review data. No hardware has been qualified or ordered.

## Try it in chat

> Design a 100 × 64 × 12 mm aluminum sensor tray with a 64 × 40 mm centered recess and a 3 mm floor. Use four 6 mm bores at X = 9 and 91 mm, Y = 14 and 50 mm. Keep at least 2 mm of material around every opening. Compare square and rounded pocket corners. Move the two right holes to X = 86 mm. Show me the failed fit if it gets too thin, then find the closest solution with a 3 mm wall. Leave the design as a preview.

To repeat the exact search, use [the study script](../examples/engineering_search.py). It checks geometry and mass. Cutting sharp internal corners with a round end mill would require a design or process change. The square profile remains a geometric comparison. Tool reach, stock, tolerances, external mating patterns and loads need separate checks.

| Video | MCP action | HTTP POST | Observed result |
|---|---|---|---|
| [1 · Moving linkage](../examples/milestones/55-linkage-travel.mp4) | `four_bar_travel` | `/v2/assembly/four-bar/travel` | Both ends clear. The first 0.5 mm gap violation falls between 54.29° and 54.33°. A later STEP pose overlaps by 148.49 mm³. Moving the post from Y = 18 to 58 mm clears the sweep. |
| [2 · Reject a thin web](../examples/milestones/56-profile-revision.mp4) | `profile_compose`, `revision_recheck` | `/v2/sketch/profile`, `/v2/revisions/recheck` | At X = 86 mm, 1.247 mm remains between the bore and the curved recess. X = 88 mm gives 3.198 mm. The 3 mm floor then governs. |
| [3 · Reroute a board](../examples/milestones/57-pcb-routing.mp4) | `eda_route`, `eda_export` | `/v2/eda/route`, `/v2/eda/export` | Both layouts pass KiCad's error-level DRC. Only the second passes the example length-difference limit. |
| [4 · Compare hardware](../examples/milestones/58-joint-options.mp4) | `joint_compare` | `/v2/analysis/joint/compare` | Five illustrative offers on the same four-bolt joint. Three fail separate engineering screens. |
| [5 · Compare 300 patterns](../examples/milestones/59-tray-search.mp4) | `study_define`, `study_submit`, `study_results`, `study_materialize` | Use the [study API](agent-studies.md) | Five workers built 300 STEP assemblies. 134 rounded and 130 square designs passed. 36 failed. Five options remain on the measured tradeoff curve. |
| [6 · Check the mating part](../examples/milestones/60-mating-pattern.mp4) | `drawing_plan`, `revision_recheck`, `fabrication_packet`, `release_preflight` | [Drawing and release routes](openapi.json) | A separate example interface requires X = 91 mm. The 88 mm revision fails two of eleven CAD checks. Restoring both holes resolves the mismatch. |
| [7 · Add machining requirements](../examples/milestones/61-filtered-search.mp4) | `study_define`, `study_submit`, `study_results`, `study_materialize` | [Study routes](agent-studies.md) | Two of the same 300 designs fit the interface. One passes the additional 5 mm cutter screen. |

The films replay geometry and measurements from these runs. The link movements use 271 solved poses. The post relocation, assembly sequence and trace reveal illustrate the edits. The board overlay uses KiCad pad and track coordinates. The search grid fills by coordinate for readability. It does not indicate elapsed compute time.

## Reproduce through a local MCP server

Run from the source checkout with the release model compiler and CAD dependencies installed. Use fresh output folders. The search can resume monitoring a submitted job from its saved job ID.

```sh
cargo build --release -p mccad-model
uv run python -m examples.engineering_travel out/linkage
uv run python -m examples.engineering_profile out/tray
uv run python -m examples.engineering_search out/grid
uv run python -m examples.engineering_inspection out/inspection
uv run python -m examples.engineering_search out/fixed --mating
uv run python -m examples.engineering_search out/milled --mating --mill
uv run python -m examples.engineering_route out/pcb
uv run python -m examples.engineering_hardware out/bolts
```

The examples use real MCP stdio calls. A client calls a direct tool with `{"request":…}` and posts the inner request to HTTP. All five new tools also run in a project-scoped `agent_session_tool`. Request that tool without arguments to discover its schema. Chat can only recheck or compare hardware on the attached accepted native revision. Accepting a preview, ordering parts and authorizing a shop release remain separate decisions.

## Keep the original and the evidence

1. Use `profile_compose` for named through openings and pocket loops. Set `floor_mm` to zero for through cuts. Each loop accepts a rectangle, a circle or an ordered line and arc sketch. Keep the returned `profile_rules` alongside the graph. `change_preview` measures stock clearance, floor thickness and material between openings on the CAD solids. Thin but valid solids remain inspectable. An impossible boolean can still fail before a STEP exists.
2. Use `change_commit` only on a passing preview. The impact report separates direct edits from changed downstream compiler fingerprints. It conservatively lists prior evidence to revisit. Low-level revision history may contain unchecked designs.
3. Call `revision_recheck` with the project and full revision ID. Provide part sheets, sections, gap pairs and purchasing inputs when applicable. Save the returned handle. After the next accepted edit, pass the new revision and `previous_review` with that handle. Outpace verifies the immediate parent, reuses the check inputs, re-ages offers and reports added or removed top-face circular openings by coordinates. A renamed hole table entry cannot silently establish identity. Retrieve `revision-impact.json`, `drawing.pdf`, section DXFs and `bom.json` with `artifact_read`.
4. Review missing references, warnings and unrun cases using `issue_list` and the report. A solved mate establishes kinematics only. Bolted joint loads, external harnesses, thermal analysis, process checks and hardware trials still require their own evidence. For a combined review supply the same handle in both the `drawings` and `bom` fields of `fabrication_packet`. The packet retains the change report and flags moved openings. The example stays blocked for missing manufacturing inputs. No recheck grants release authority.

## Hold the interface fixed through revisions and search

The first study treats X as a preference. The second uses a **separate assumed mounting specification** that fixes the holes. The nominal centers are (9, 14), (9, 50), (91, 14) and (91, 50) in mm. The allowed center displacement is 0.10 mm radially and the diameter is 6 ± 0.05 mm. These are example inputs. Never derive a mating requirement from the part being tested.

Pass [the four named checks](../examples/engineering_inspection.py) in `sheets[].opening_checks` to `drawing_plan`, `drawing_generate` or `revision_recheck`. An empty list disables the check. Each requirement has a disjoint search circle of radius `capture_radius_mm`. This associates a nearby CAD opening even when it misses tolerance. Missing, ambiguous, unmatched and out-of-tolerance circles all block the packet. Outpace measures circular inner boundaries on the highest horizontal face in the part frame. Blind holes, counterbores and through holes can share the same top edge. Review their depths and threads separately.

Page 5 of each PDF in `inspection` shows the result. The CAD columns in `inspection-plan.csv` record three spans, four radial errors and four diameters. The inspection fields stay blank for physical measurements. The corrected example still requires review of the changed pattern and unconfirmed source of the 104 × 68 × 12.7 mm blank. A packet with circular openings but no specified pattern now raises a review exception for manufactured parts.

For `native_grid.v1`, supply the same checks under `requirement.opening_checks.plate` and set `requirement.cutter_diameters_mm.plate` to 5. Replace `plate` with the part ID. Each worker reopens the part STEP and writes `opening-inspection.json` and `cutter-access.json`. The screening pass ranks preferences. Exact checks govern promotion. In 0.19.13 these checks had to be carried into later drawings manually. [Version 0.19.14](validation-cycle.md) preserves the named specifications on promotion and checks them after edits.

| Same 300 variants, five workers per study | Passed | What changed |
|---|---:|---|
| Geometry, wall and mass | 264 | Five alternatives trade off mass, wall and distance from the preferred position. |
| Add the fixed mounting specification | 2 | Both pockets fit at X = 91 and Y = 14 / 50 mm. The lighter square pocket ranks first. |
| Also require a 5 mm round cutter | 1 | The 141.82 g rounded tray remains. The square recess leaves 5.365 mm² out of reach. |

Compare identical IDs in all three CSV files. The archive stores the 300 geometry variants once and includes the detailed third-run reports under `milled/checks`. The seven clips are CAD replays. Color overlays highlight measured features. The final grid displays the same alternatives under successive requirements.

The cutter screen offsets top-face line and arc loops inward by the tool radius, expands the center region by that radius, and measures the planar difference. A 5 mm cutter leaves (4 − π) × 2.5² mm² at the four square corners, consistent with the STEP result. Circular openings use their measured diameter. Missing openings, split offsets and unresolved shapes cannot pass. The area threshold is 0.000001 mm². This plane check cannot establish entry, full-depth reach, workholding, holder clearance, runout or a safe toolpath. Use the separate CAM workflow for setup and removal checks.

## What each check covers

- **Linkage** · The solver checks diagonal extrema and toggle angles for closure. It bounds speed at the coupler pivot using the worst transmission angle. For each interval, it subtracts the relative speed bound times half the angular span from a midpoint gap, with 0.002 mm placement allowance. Subdivision proceeds in travel order. A finite budget or near contact can give `unresolved`. Reported bounds apply to four separate planar layers, cylinders and full-height posts. Bores count as filled for non-mating clearance. Radial and layer gaps are separate. A blocked envelope needs an exact solid check at the witness.
- **Sketches and exchange** · Seeded drivers accept construction points and orientation locks. A flipped triangle blocks regeneration. Small unresolved systems with at most 12 points and 24 relations attempt a deletion test for a locally irreducible conflict. This is seed-dependent. For imported STEP use `assembly_edit` with a single leaf ID and a local face. For example, `{"op":"pocket","target":"leaf_id","face":"+z","center_mm":[10,0],"size_mm":[24,12],"radius_mm":2,"depth_mm":4,"min_wall_mm":1}`. Supply the complete former recess in `previous` to refill it before cutting. Six outer planes are supported even for a rotated occurrence. The operation checks the floor, collar, removed volume and readback. Per-face finishes require an explicit remap and currently block the edit.
- **Search** · `linked` on a native grid axis drives other dimensions from the same value. Set `mirror` and `offset_mm` to use offset minus value. Hard profile rules reject candidates. `preferred_wall_mm` adds a separate shortfall objective. Ranking rounds mass to 0.000001 g to remove numerical noise and retains unrounded values in evidence. A tradeoff curve describes the tested grid and specified objectives only.
- **Hardware** · Same nominal bolt diameter and envelope, fixed CAD, common load scenarios, per-option declared limits and supplier snapshots. Optional force ranges use the difference between two load states per active site at a supplied cycle count. They do not predict fatigue life. The sample uses invented fixture ratings and prices, a batch of eight and ten-piece packs. Stock flags and price age are independent of engineering results. Changing the hardware geometry requires a new revision.
- **Electronics** · Provide an unrouted, numbered two-pad front SMD net on a rectangular board. Outpace searches a bounded eight-direction grid with pad, trace, drill and edge clearance. Endpoint displacement must fit the pitch. Order matters. For a layout change, move the connector on the unrouted parent and reroute. A length check does not establish differential coupling. KiCad CLI 10.0.8 ran the independent error-level checks in the example. Set `MCCAD_KICAD_CLI` if the executable is outside the standard installation. Without it, routing stays unverified and fabrication export is unavailable. The example has no schematic. Export reopens the job index, checks layer references and file endings, compares round drill dimensions and verifies the presence of requested straight copper strokes. Other geometry, masks, plating and manufacturing still require review.
- **Team work** · Opposing changes to the same named cut tool trigger a whole-tool conflict. Choose the source, target or base in `revision_merge_preview` and inspect the fresh preview. On a team connection use `review_comment` with `review.action=list` and `include_ancestors=true` to follow anchored comments through both parents. Identity is based on named features and occurrences. Arbitrary face correspondence remains open.
