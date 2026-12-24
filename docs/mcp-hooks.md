# MCP hook inventory

[Check a revised design](validation-cycle.md) covers saved specifications, review history, swept electrical branches, machining replay and desktop scene selection.

The [hook registry](../contracts/mcp-roadmap.csv) lists the currently advertised MCP tools for the [primary-CAD roadmap](roadmap.md). It has 205 generally available hooks, thirteen desktop-only hooks and six team-service hooks. The roadmap tracks the engineering and release work required beyond these first implementations.

| Family | Available today | Next user-visible capability |
|---|---|---|
| [Project sharing](distribution-sharing.md#share-a-native-project-in-outpace-01935) | `project_share`, `grotto_project` | Verify device approvals and direct transfers between separate Macs. |
| Preview a Design choice | `viewer_design_preview` | List choices and export the native diagram. Optionally preview in the active Design without submitting chat. |
| [Test pickup paths](goal-based-design.md#compare-contact-paths) | `viewer_path_compare` | Run matched contact simulations and export a synchronized HTML replay, counts, localized jam events and a time step check. |
| [Compare layouts](goal-based-design.md#compare-layouts) | `viewer_goal_compare` | Return a local HTML comparison of retested layouts for a pinned study and project branch. |
| [Files](design-studio.md#start-fresh-and-restore-projects) and [libraries](distribution-sharing.md) | `viewer_files`, `viewer_libraries` | Restore projects, request a confirmed purge, inspect library sizes and prepare for offline use. |
| [Design Studio](design-studio.md) | `studio_chat`, `studio_history`, `studio_control` | Local stdio for chat, queued edits, marker strokes, revision history, background STEP status, retry, cancellation and replay. |
| KitBot Lab | [`kitbot_trial`](kitbot.md) | Return the frozen task, check a model proposal or solve the grid without a provider call. |
| Unlabeled assemblies | [`mechanism_recognize`, `mechanism_review`, `mechanism_video`](mechanisms.md) | Extend geometric hypotheses to confirmed motion with independent evidence. |
| [Reference PDFs](sketch-chat.md#search-a-reference-document) | `workflow_attach`, `workflow_read`, `workflow_pdf_search` and session action `search_project_pdf` | Validate mixed text and scanned technical figures. |
| [Drawing constraints](sketch-chat.md#build-and-edit-locally) | `drawing_inspect`, `drawing_preview`, `drawing_step`, `viewer_set_view` | Infer editable features from STEP solids. |
| [Sketch & Chat](sketch-chat.md) | `sketch_submit`, `sketch_read`, `sketch_chat` and session action `sketch_preview` | Associate strokes with precise 3D faces on imported assemblies. |
| Picture reconstruction | [`image_trace`, `image_to_cad`](vision-and-robots.md) | Register oblique product photos and expose per-feature uncertainty. |
| Feed interruptions | [`roller_recovery`, `roller_redesign`, `roller_replay`](roller-recovery.md) | Compare drive interventions, check guide fit and revisit a single trial. |
| Roller geometry | [`roller_survey`, `roller_compare`](roller-bank.md) | Measure a CAD assembly and rerun transport comparisons. |
| 3D contact and redesign | [`material_identify`, `transfer_3d`, `stereo_reconstruct`, `transfer_redesign`, `drive_redesign`](spatial-contact.md) | Check later footage, uncertainty and new hardware. |
| Prototype tests | [`guide_observe`, `guide_study`, `video_rig`, `video_signals`](prototype-studies.md) | Register a mechanism, align logs and compare generated guides. |
| Footage | [`video_inspect`, `video_track`, `video_replay`](video-tracking.md) | Review visible motion and compare planar travel with a registered CAD occurrence. |
| Intake motion | [`robot_articulate`, `robot_motion_pose`, `robot_motion_compare`, `robot_video_review`](intake-motion.md) | Check deployed swaps, passage and annotated evidence. Validate with calibrated trials. |
| Imported robots | [`robot_subsystems`, `robot_hybrid_study`, `robot_hybrid_export`, `robot_field`, `robot_mount_check`](reefscape.md) | Attach adapters to measured mounting interfaces and validate moving pickup paths. |
| Robot comparison | [`robot_inputs`, `robot_compare`, `robot_hybrid_preview`](vision-and-robots.md) | Support multi-interface adapters, steering dynamics and game-specific trials. |
| Local agent sessions | `agent_session_start`, `agent_session_tool`, `agent_session_handoff` | [Discover the same 97 actions as native chat](agent-studies.md). Test every action under each permitted role. |
| Workspace, model and revisions | `review_history`, `workspace_capabilities`, `project_create`, `project_configure`, `requirements_read`, `requirements_update`, `project_list`, `project_open`, `project_bundle`, `project_import`, `project_clone`, `revision_list`, `revision_diff`, `revision_branch_list`, `revision_branch`, `revision_merge_preview`, `revision_restore`, `design_schema`, `sketch_solve`, `model_tree`, `feature_plan`, `geometry_query`, `geometry_measure`, `reference_resolve`, `change_preview`, `change_commit`, `revision_read`, `revision_write`, `revision_build`, `profile_compose`, `revision_recheck` | Project templates, geometry-bound parameters, general sketch constraints, arbitrary geometry references and live synchronization. |
| Exchange and delivery | `artifact_register`, `cad_import`, `cad_export`, `cad_heal`, `cad_validate_exchange`, `assembly_review`, `assembly_match`, `artifact_read`, `artifact_manifest`, `drawing_plan`, `drawing_generate`, `fabrication_packet` | Broader surface and solid repair, artifact manifest discovery, more CAD formats, GD&T and process-specific shop packets. |
| Assembly and motion | `four_bar_solve`, `four_bar_travel`, `assembly_edit`, `assembly_revision`, `assembly_layout`, `assembly_tree`, `assembly_solve`, `assembly_mate_plan`, `assembly_verify`, `assembly_check_fit`, `assembly_sweep`, `design_motion`, `motion_case_plan`, `motion_run` | Closed-loop mates, tolerance analysis and service access. |
| Design studies and jobs | `design_synthesize`, `study_screen`, `candidate_build`, `enclosure_sweep`, `study_define`, `study_submit`, `study_results`, `study_materialize`, `job_status`, `job_list`, `job_events`, `job_cancel`, `job_retry`, `assembly_job_start`, `assembly_job_query`, `assembly_job_cancel` | GPU meshing, remote workers, broader architecture generation and unified job queries. |
| Catalog and procurement | `catalog_list`, `equipment_catalog`, `catalog_search`, `catalog_part_get`, `catalog_offer`, `catalog_lock`, `bom_generate`, `bom_compare`, `order_list_export`, `project_parts`, `project_production`, `project_print_bed` | Supplier geometry retrieval, broader interface matching and account-qualified availability. |
| Materials and mass | `material_lookup`, `material_assign`, `mass_properties` | Broader materials and stock with manufacturing-process evidence. |
| Evidence and release | `design_inspect`, `qualification_gate`, `qualification_replay`, `joint_check`, `joint_compare`, `analysis_case_plan`, `analysis_run`, `analysis_result`, `thermal_case_plan`, `thermal_run`, `thermal_result`, `evidence_add`, `evidence_read`, `release_preflight`, `issue_list`, `release_authorize`, `release_publish`, `simulation_export` | Assembly contact cases, more solver adapters and managed team release workflows. |
| Viewer | `desktop_context`, `desktop_present`, `viewer_open`, `viewer_context`, `viewer_highlight`, `viewer_compare`, `viewer_set_view`, `viewer_measure_selection` | Persistent topology selection, broader overlays and richer comparison controls. |
| Engineering review | `engineering_review` | More clearance profiles and automatic reevaluation of changed interfaces. |
| Electronics | `harness_assembly`, `harness_tree_solve`, `circuit_power_budget`, `eda_import`, `eda_design_read`, `eda_plan`, `eda_route`, `eda_validate`, `mcad_ecad_check`, `eda_export`, `harness_plan`, `electromechanical_plan`, `electromechanical_commit` | General schematic and layout editing, branched harnesses and broader simulation. |
| CAM and team sharing | `cam_sequence`, `cam_setup_plan`, `cam_simulate`, `cam_post`, `project_members`, `project_access_update`, `review_comment`, `audit_list`, `team_session`, `team_checkout` | Additional machining and controller profiles, in-app team review and service backup and restore. |

The `status` and `milestone` columns separate live capabilities from proposed work. `roadmap_ids` ties each row to a requirement. `effect` identifies what a call can do. `variant` marks existing tools whose effect depends on the operation input.

## CAD Chat and Codex

With ChatGPT via Codex selected, Agent is the default for ordinary project chat. It uses the local Codex app-server with a saved thread per project and branch. Each turn registers the Outpace MCP tools against that turn’s current workspace, selection and brief. Codex can search the web and run scratch calculations. CAD changes stay in preview for your review. The Environment action checks constraints that could rule out a design. Agent chat can continue without a separate environment review.

The information button next to Agent lets you start a new thread or opt into the Codex memories and connections configured on this Mac. The latter can share context with other services. It starts off disabled. A new thread retains the design and recent Outpace messages. Manage Codex’s independent history in Codex, including after deleting a local project. On sign-in or thread mismatch, return to the original account or start a new thread.

Guided uses a fresh session and the step-by-step workflow. Switching back to Agent resumes its project thread and includes recent Outpace context. Dedicated review, early comparison, first-draft and STEP inspection actions continue to use their narrower tool sets. Both Codex modes allow up to 25 minutes per turn. Stop is available during generation.

Agent can use the chat-only **show_interactive_view** tool to add a title and self-contained HTML with inline SVG, CSS or JavaScript. Open the card to explore the view beside chat. The sandboxed window has no host bridge or file access. Its controls only change the illustration. Describe a change in chat to update the design. See the [native comparison and capture recipe](../desktop/tests/user-chat.md#compare-persistent-agent-and-guided).

## Proposed contract rules

- Return structured schemas with version, units, frame, capability profile and affected entity IDs. Page large results and use signed handles for geometry, analysis and downloadable artifacts. Preserve the same semantics through MCP, HTTP and the native app.
- Accept JSON data scoped to a project and a pinned revision. Read selections from the viewer as stable references plus revision and configuration. Return stale, missing or ambiguous references as actionable diagnostics.
- Route changes through a typed plan, exact verified preview and checked commit. A preview records its base, operation digest, issues and proposed outputs. Commit checks the base, approved digest and authorization and deduplicates retries. Approval and release are explicit separate operations.
- Return a job ID for long-running work and durable results by signed handle. Expose queued/running/cancelling/completed/failed state, progress, structured errors and retry behavior. A successful cancellation preserves any already committed revision.
- Grant only relevant tools for the active workspace and actor. Reviewers can inspect and compare with scoped read access, editors can commit within their branch, and release approvers can authorize a pinned evidence set. Use per-project credentials on a local or private server. Provider sign-in and tokens stay in the app's connection layer.
- Discover the installed set with MCP `tools/list`. Keep the Mac viewport tools optional for headless use. A user selection or completed job can update the app through local events with a polling fallback. Clients can start with a smaller task-specific set of CAD operations.

## First vertical slice

1. Discover capabilities, create a project and capture dimensioned requirements. Attach supplier geometry through a scoped upload if needed.
2. Solve a sketch, compile a feature plan, preview the solids and return exact measures or issues. Review the sketch, solid and clearances in the viewer.
3. Compare alternatives, highlight the issue and propose the repair as a new checked preview.
4. Commit the exact selected preview against its base. Generate STEP and viewer files from the accepted revision, validate readback and return the export manifest.
5. Reopen the same revision by handle. In a separate run, inject a stale base, failed worker and ambiguous geometry reference and verify that the user can resolve each through the same interface.

The [Mac pilot guide](mac-app.md) shows the current connection and viewer behavior. The [provider plan](chat-providers.md) covers subscription sign-in work.

The [blank project walkthrough](project-setup.md) exercises capability discovery, requirement editing, signed approval, creation of the first solids and STEP readback through one MCP workspace. Use `project_configure` to bind named parameters to dimensions and stage exact geometry for named configurations. `model_tree` reports the bindings on their owning features.

Use `engineering_review` on a signed result to inspect geometry changes, calculations and planned wires. Use `circuit_power_budget` for a standalone voltage-drop case. [Example requests](engineering-review.md#call-the-engine)

Use `electromechanical_plan` to stage a connector move with the linked CAD, harness and electrical outputs. `electromechanical_commit` applies the signed package after explicit approval. Model-based CAD Chat can stage the same option in the attached project. [Synchronized electronics workflow](electromechanical.md)

For the [operating environment review](goal-based-design.md#review-the-operating-environment), the desktop sends `goal_task=discover` through the chat MCP connection. Only `read_project_workflow`, `search_project_pdf` and `present_operating_context` are available. The last tool verifies quoted dimensions against project inputs and returns a decision card. The comparison request carries the confirmed choice. A single matching brief save can acknowledge that choice. Changes to sources still require another review.

The app also uses a scoped MCP profile for an in-app turn. It exposes `design_schema`, `sketch_solve`, `sketch_preview`, `revision_read`, `model_tree`, `feature_plan`, `project_configure`, `geometry_query`, `geometry_measure`, `reference_resolve`, `change_preview`, `assembly_tree`, `assembly_solve`, `motion_case_plan`, `motion_run`, `material_lookup`, `material_assign`, `mass_properties`, `analysis_case_plan`, `analysis_run`, `analysis_result`, `drawing_plan`, `drawing_generate`, `fabrication_packet`, `release_preflight`, `mcad_ecad_check`, `harness_plan`, `simulation_export`, `joint_check`, `joint_compare`, `catalog_search`, `catalog_part_get`, `catalog_lock`, `bom_generate` `engineering_review` and `plate_preview`. The app pins the project and base revision for each turn. The user applies a signed preview directly in the pane.

## Active desktop file

Use `desktop_context` to read the editor, active panel, selection, preview, unread counts and highlighted changes. `workflow_focus` takes the active project and branch. Send `files` or `library` for the file switcher. Use `environment`, `options`, `design`, `simulate`, `checks`, `electrical`, `parts`, `make` or `history` for a section. Use `exports` for fabrication files, including from older integrations that used `files` before 0.19.54. The legacy `brief` alias still opens Environment. For a STEP use `viewport.placement_project` to focus a panel, and the thread and revision in `viewport.placement` for placement commands.

The following MCP payloads use the local app's workspace. For authenticated HTTP on the local machine, POST the inner `request` object to `/v2/placements/action` or `/v2/make`. Replace example identifiers with returned values.

```json
{"name":"placement_action","arguments":{"request":{"thread":"board_example","command":{"op":"explore","revision":0,"target":"1.7","view":"front","range_mm":25,"gap_mm":1}}}}
```

Read `status` and `parts` before an edit. A `click` or `select` returns the selection token. Use `preview` with that token, the selected target and projected arrow coordinates. Use the resulting preview ID as `token` for `sweep`, `apply` or `undo`. A wire request uses `op=wire` and two instance IDs in `target` and `sink`, plus an optional `label`. Remove a connection with `unwire` and its wire ID. Refresh the file after external changes.

```json
{"name":"make_action","arguments":{"request":{"thread":"board_example","revision":0,"op":"stl","target":"1.7"}}}
```

For a saved native result replace the STEP thread, revision and target with `run` and `filename`. STL returns a signed artifact handle, file name, triangle count and units. To read stock send `op=inventory` and either the run or the board thread and revision. To set a count send `op=count` with the same scope, `item` from a returned row's `id` and integer `pieces`. Null clears the count. These two tools are local workspace operations. Team credentials cannot edit a Mac user's private placement board or inventory.

## Design studies

Use `workspace_capabilities` to discover CPU and optional Metal Pareto support. Use `study_define` and `study_submit` to run a signed design brief with a ranked, diverse or uniform shortlist. Poll with `job_status` or read incremental events with `job_events`. Use `study_results` to inspect the Pareto frontier, verified candidates and rejected candidates. Exactly checked options include handles for `artifact_read` and `desktop_present`. `study_materialize` starts a review of a passing option and `change_commit` applies the approved change. [Design study walkthrough](design-search.md)

## Private team service

The `--team-mcp` connector advertises the tools allowed by the member’s project role. It adds invitation management, project review, audit retrieval and checksummed offline checkout. The server checks permissions on each request. [Team setup and replay](team-review.md)

## Exact geometry and tolerance review

Resolve named occurrences, exact subshapes and native design datums with `geometry_query`. Use `geometry_measure` to measure trimmed distance, bounds, radii, supporting angles and axis offsets, with optional limits and a signed viewer report. `reference_resolve` follows supported identities across revisions and returns candidates when a match needs review. The Mac connector adds `viewer_measure_selection` to snap a clicked point to exact CAD. [Geometry review workflow](metrology.md)

`tolerance_evaluate` binds dimension chains to exact CAD measurements and source records for each variation. It provides worst-case bounds, contributor sensitivity and optional statistical results in a signed Mac review bundle. [Tolerance workflow](tolerance.md)

## Mac Design choices

In an Agent conversation, the turn-scoped `share_design_finding` tool posts one sourced insight and optionally two sketched directions. `project_chat_read` includes a `research` object on these updates. Each choice contains a label, tradeoff and sketch. The source is a citation and the image field is an optional public image URL. A successful preview adds base64 JPEG data to `jpeg` asynchronously. Poll for image updates even when the message count stays the same. A failed preview keeps its source links. A selection is a preference, separate from an applied revision. For the isolated native test window, `user_view` reports liveReply, decisions, findings, referenceImages and missingImages. Use `user_type` and `user_return` while liveReply is true to test in-turn feedback.

Use `project_chat_progress` with the project and branch to read the latest available chat activity. It returns the most recent 64 public steps, their total count, a current phase and Unix timestamps in seconds. Parallel tool durations can overlap. A completed tool call means the call returned successfully. Check the design results separately. The desktop shows the latest action above the composer. Click **Show activity** or **Last run** for the list and copy control. Missing or mismatched traces return `found=false`. No model thoughts, tool arguments or provider error text are included.

Environment and Options support local, unscaled illustrations. Supply `report.view` for the use setting and `choice.view` for changes in operating conditions. For a design question supply `views` in answer order. Supply `diagram.view` for each proposed approach. Each illustration takes a caption, 2–24 primitive shapes with relative centers, sizes and finishes, and an optional motion arrow between two points. Keep the setting and framing consistent. Use the highlighted surfaces to explain how the object interacts with its surroundings. These views carry no dimensions or simulation results.

For the active project and branch, use `viewer_design_preview` with `section` set to `environment`, `options` or `design` for the corresponding text summary. Set `image` to true for a PNG. Use the options result to get the exact concept IDs and review version. Calling the preview tool alone leaves the selection unchanged.

Before a structured review, the two visual sections can return `presentation=chat_decisions` with the open question, its choices and any matching answers. An exported diagram is read-only. The choice labels in these early cards are answers for chat, not CAD concept IDs. For testing, see the [isolated native chat guide](../desktop/tests/user-chat.md).

To select an option, call `workflow_focus` with `panel` set to `design`, `concept` set to the ID and the matching `review_version`. Check the command receipt with `viewer_context`. This opens Design and remembers the selection without generating or applying CAD. With a paused chat queue, you can still select an option by its title, illustration or **Select design** button. The pending message stays paused. An option with no linked model opens its concept details. Resolve queued messages before generating CAD. An earlier review cannot select an option after the brief changes. The legacy `brief` panel opens Environment.


Use `viewer_design_preview` with `project` and `branch` matching the active Design. Omit `section` to preview an environment direction. Copy an exact `choice` from `choices`. Set `image: true` for a diagram in `png_base64` or `show: true` to change the visible selection. The returned `command` can be checked with `viewer_context`. Look for an applied receipt and the chosen label in `viewport.design_diagram.selected`. Omit `choice` with `show: true` to return to the saved direction. Previewing either direction remains available with pending chat. Generating comparisons waits until Chat is idle and the queue is clear. A paused queue has controls beneath the question. **Resume** sends pending messages. **Edit** moves a message back to an empty composer without sending it. The preview itself sends no request to a model. The [MCP example](../desktop/tests/design_preview_mcp.py) exports each choice.

## Mac concept motion

Use **Options → Compare motion in Simulate** or open **Simulate** to play the current concepts on a shared clock. You can pause, scrub, jump to a stage, change speed or save an MP4. When more than two concepts have motion, choose a pair in the player. Environment headings and constraint labels summarize each point. Expand them for the original wording, assumptions and sources. Copy controls include the hidden details.

A moving concept can include a `diagram.view.sequence` in its review. Its scene parts start at rest. Specify 2–6 phases with `at` percentages beginning at zero and a short `title` and `action` for each. Each move references zero-based `parts` in that view and increasing `start` and `end` percentages. Supply a relative `travel` vector, a world `axis` and signed `degrees`, or both. A shared `pivot` rotates the group around that point. Each part otherwise turns around its own center. Moves build on earlier moves in order. Static views can omit the sequence. Two older handheld opener layouts also have built-in cutaway illustrations.

Use `workflow_focus` with `panel` set to `simulate` to open the player. For a read-only preview call `viewer_design_preview` with the project, branch and `section` set to `simulate`. It returns the first two moving concepts available in the current review, phase descriptions, playback duration and `verified_physics=false`. Include `image=true` with a fractional `position` from 0 to 1 for a PNG. Request `movie=true` separately for the complete `mp4_base64` clip. Playback and export run locally without a model call or CAD revision. Timing and contact are illustrative. Use separate engineering checks for clearance, force and performance.

The [MCP example](../desktop/tests/motion_mcp.py) verifies that exporting leaves the project, conversation and design choice unchanged.

```sh
python desktop/tests/motion_mcp.py PROJECT OUTPUT --movie --frames 0 25 50 75 100
```

## Mac viewer comparison

Open a pinned revision with `viewer_open`, compare two signed previews with `viewer_compare`, and inspect structured review evidence with `issue_list`. The desktop connector can highlight or isolate the occurrences tied to an issue and apply a shared camera, wireframe or section. `viewer_context` returns the active comparison and each command’s receipt. [Viewer comparison walkthrough](viewer-comparison.md)

### Bring a local preview into Files

Use the Outpace package's local MCP helper for a new, unapplied design created in a separate test workspace. Run it from a checkout with the project dependencies installed. Point it only at two trusted, local Outpace workspaces you control. Finish the source chat first.

```sh
python -m mccad.draft_handoff \
  --source "/path/to/test/workspace" \
  --destination "$HOME/Library/Application Support/McCAD/Workspace" \
  --project design-example
```

1. Call `inspect_draft` with no arguments. Confirm the title, number of messages, preview, parts and number of iterations.
2. Call `add_to_files` with `expected_run` from the desired option, `expected_version` from the workflow version and `expected_messages` from the message count. This copies the conversation, workflow, preview and checkpoints. Files refreshes automatically. The active project stays open and the user still controls Apply.
3. Call `viewer_files` and `project_chat_read` on the destination app to verify the arrival. Use `project_parts` with the returned destination handle and `refresh: false` to inspect saved assignments.

The helper is restricted to main-branch drafts with all previews and iterations from the current turn. It checks the source receipts and file hashes and creates destination receipts for those same files. It does not copy signing keys, account settings, traces or other projects. It refuses to overwrite existing projects or restore trashed projects. It does not support attached references, imported assemblies, flow studies, sketches or accepted revisions.

## Assembly colors

The desktop CAD viewer starts with **View → Part colors → Muted contrast**. It uses six muted shades. Nearby bounding boxes get priority for contrast and separated copies of a mesh can share a shade. This is a visual approximation and makes no claim about contact or material. The selected body turns teal. **Original colors** restores the source appearance. Single bodies, analysis overlays and paired comparison views retain their own colors. Color changes leave the design and exported geometry intact.

On the desktop, send `viewer_set_view` the open `run` and `part_colors` set to `Muted contrast`, `Original colors`, `Color by occurrence` or `Color by mate group`. Check the command receipt in `viewer_context` and inspect `viewport.part_colors` and `viewport.muted_count`. Selecting a body in the muted assembly also reports `part_swatch` and `selection_swatch`. Use `--colors` with the native production check below to capture the same CAD and camera in three color modes.

## Per-part make or buy comparisons

Open a CAD result in **Parts**. Click an occurrence on the assembly or select a part in the list. The isolated image uses the selected CAD mesh. The small process sketch illustrates a manufacturing idea. Select 1, 100 or 100,000 products, then choose a method. The cards show the parts subtotal per product, the selected part's cost per required piece and the batch subtotal. Each quantity starts with the lowest priced candidate for each CAD part. An unpriced selection is excluded and the subtotal is flagged as partial.

For in-house work, `routes[].piece_cost` gives `material`, `allowance` and `labor` in cents per piece. The operator rate `hourly` is in cents per hour. Multiply the three costs by the number of pieces and add one setup charge for that part. The 50% material allowance is a rough shop assumption. A print uses CAD mass and does not include slicer data, infill, electricity or printer time. The volume cards count each part setup separately. Use **Shared print bed** for a single prototype plate.

**Enter cost** substitutes an all-in USD batch amount for one method and volume. Include tooling, freight and any extra units you must buy. **Reset** removes this part's choices and entered amounts for this volume. Comparisons are temporary for this CAD result in this window. Changing the model clears them. **Draft change in Chat** sends the proposed change for review using the active chat engine. The costing controls themselves do not edit CAD, update sourcing assignments, contact suppliers or place orders.

Use the information button for model assumptions. Family estimates use the model's density, part name, feature operation and mass. The installed rates, processing times, setup charges, freight, tooling, minimum quantities and start delays are illustrative inputs. Confirm materials, feasibility, tooling life, supplier capacity and site-specific costs separately. Each distinct CAD part is costed independently. Repeated occurrences share a batch. The model excludes final assembly, extras, duty, taxes, inspection and qualification. A matching saved USD purchase offer uses its sales pack, minimum packs and order multiple. A stock suggestion without a listing needs a fit check and a price. Unknown material or mass leaves fabrication unpriced.

* Call `project_production` with a signed `handle` from `workflow_read` evidence for offline estimates. Optional `occurrence` filters detail while preserving assembly totals. Optional `quantity` narrows the batch. `price` is per sales pack, `setup`, `tooling`, `freight` and `batch` are integer USD cents. Divide a part batch by `required` for its effective unit cost. Divide the assembly subtotal by product volume for the per-product parts cost. Check `missing` before using the result. `project_parts` still returns sourcing assignments and prices independently.
* The project-scoped chat tool `estimate_viewed_parts` accepts the same optional `quantity` and `occurrence` filters to return offline `scenarios`. Omit both to request a vendor price refresh.
* In the desktop app call `viewer_production` with the matching `handle`, `occurrence` and `quantity`. Omit `route` to keep the selected method. Choose one of the returned route IDs and optionally pass `batch_minor` for an entered amount. Use `route=auto` to reset that part and quantity. Read `viewer_context` with the returned command ID and check the receipt and `viewport.production` for the active selection, modeled subtotal and missing part count. These temporary overrides affect the viewer only.
### Shared print bed

In **Parts → Shared print bed**, start with the suggested printable parts, or choose 1–32 occurrences with individual STL files. **Slice selected parts** runs Bambu Studio locally on macOS. Install it in Applications and save compatible built-in Bambu printer, process and filament presets. Outpace uses the first filament, stock preset values and the slicer's default plate type. Check the resulting settings. Custom profiles and unsaved changes are unsupported.

Switch between **Home prototyping** (filament) and **Commercial manufacturing** (the same filament plus one setup, handling and optional machine time). Both use the same slicer output. The separate comparison leaves CAD, sourcing and volume card estimates unchanged. Re-slice after changing the parts or printer presets. The diagram shows first-layer outer walls where available. The time is a prediction, and the estimate excludes electricity, failures, finishing, tax and shipping. Verify fit, orientation, supports and material suitability separately. No printer commands are sent.

* Call `project_print_bed` with a signed CAD `handle` and `occurrences`. Use `project_production` to find `has_stl` and occurrence IDs. All selected items must fit on one plate. The tool verifies the signed part meshes and checks the exported plate for missing, skipped and out-of-bounds items. It returns the settings, part IDs, predicted total `seconds`, `grams`, slicer runtime `slicing_seconds`, toolpath checksum and both `cost` amounts. Local temporary files are discarded.
* The profile supplies the filament rate in USD/kg. Optional MCP overrides include `filament_per_kg_minor`, `setup_minor` (800), `operator_minutes` (9), `operator_hourly_minor` (4500) and `machine_hourly_minor` (0). Monetary amounts use USD cents. These are planning assumptions.
* To show this in the app, call `viewer_production` with the matching `handle`, `occurrence`, `quantity` 1, `cost_mode` set to `home` or `commercial`, optional `bed_occurrences` and `slice_bed` true. Poll `viewer_context` for an applied receipt and `viewport.production` with `seconds` or `error`. Change only the cost mode with `slice_bed` false to compare without slicing again. Omit these fields to return to the volume cards.
* To reproduce the UI test, run the following in a checkout with test dependencies. Use the local preview handoff above to add a draft to the test directory's new, empty workspace before running the last command. The test opens that draft through MCP, verifies each part across all volumes, exercises cost overrides and saves native screenshots in the test directory. Add `--bed` to verify both shared plate costs with local Bambu Studio.

```sh
app=/Applications/Outpace.app
trial="$(mktemp -d)/production"
bash desktop/prepare-user-mcp.sh "$app" "$trial"
mkdir "$trial/workspace"
# Copy the draft through the handoff MCP helper using "$trial/workspace" as destination.
python desktop/tests/production_mcp.py "$app" "$trial" PROJECT CONCEPT --focus PART_ID
```
