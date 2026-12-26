# Getting around Outpace

Press **⌘N** and describe what you want to build. A teal highlight connects the active conversation to its name under **Projects**. Use **Projects → … → Connections** to [connect design files](project-connections.md).

## Work on a subsystem or prototype

1. Select **Main design** or an existing subsystem. Click **+ Add** beside **Designs**.
2. Choose **Subsystem**, **Prototype** or **Final version**. Name the new conversation. A subsystem can start with an empty canvas or an editable copy. A final candidate starts from the CAD in view.
3. Choose **Create**. The new design has its own CAD, drafts and Agent session. A snapshot of the parent's brief provides context. A copied assembly keeps its interfaces. If you selected a part, the new design focuses on that occurrence.
4. To make a variation of just one subsystem, select it before choosing **+ Add**. You can also click a part and choose **Prototype…** below the canvas.

Each design has a separate entry in Files. Applying a change affects only that design. A final version is an independent candidate for review. It does not automatically merge other branches, copy test results or approve manufacturing. Removing a parent from Files leaves its children accessible.

## Discuss and copy

Open **More topics** under the active design for **Simulation**, **Test results**, **Environment**, **Make** and other tools. Topics appear automatically when they have messages, drafts or new results. Each has its own draft. Click a topic to see its conversation and relevant tools on the left. Topic changes alone never send a message. Older messages with no topic stay in the main conversation.

**Copy thread** copies every message in the current view. Click the text and press **⌘A** then **⌘C**, or drag across messages to select a passage. The small copy icon next to a message copies its full text. Whole-message copies preserve Markdown. Choose **All messages → Copy all** for every topic in the active design. Select a topic on the left to resume typing.

## Inspect CAD

Use **Versions** inside the canvas to view another saved CAD preview. **Return to current** leaves a historical preview. View, drawing, units and inspector controls stay with the model. Click a part to show **Details**, **Move**, **Make or buy** and **Files** below the model. These use the selected occurrence and the visible version. A fixed joint can limit movement. Closing details clears the selection. Imported STEP assemblies have their own placement pane.

| What you want to do | Where to go | MCP panel |
| --- | --- | --- |
| Switch project or manage Trash | Files | `files` or `library` |
| Review use, priorities and limits | Environment | `environment` or `brief` |
| Compare alternatives | Options → Choose & build CAD, Select design or Open design | `options` |
| See the design | Main design → Design details | `design` |
| Play concept motion | Simulation → Simulation tools | `simulate` |
| Review evidence and open issues | Test results | `checks` |
| Inspect wiring and power | Electrical | `electrical` |
| Compare production routes and cost | Parts | `parts` |
| Shop, make and assemble | Make → Create instructions in chat → Assembly | `make` |
| Get files and fabrication tools | Make → Exports | `exports` |
| Inspect saved changes | History | `history` |

**Opening STEP.** ⌘O opens the placement workspace. The workspace … menu also offers a standalone review and a specialized opening inspection. The inspection uses a local copy of the priorities. **Back to CAD Chat** closes the inspection. Creating or approving a repair is a separate decision.

**Using MCP.** Call `workflow_focus` with the active project, branch and panel. Poll the exact command receipt with `viewer_context` until applied or rejected. Export tools report `panel=make` and `details=true`. Use `project_chat_read` with `topic="simulate"` to read only the Simulation thread. Omit `topic` for the full conversation. The topic filter runs before pagination. For independent designs, `project_chat_read` and `project_chat_list` include an optional `designLink` with the kind, parent project and branch, and the source run when copied. Before 0.19.54 the name `files` opened Make. Change older integrations that need output files to `exports`. The stored activity type `files` still describes output files. STEP placements have their own panel set and no Environment.

## Design decisions and versions

For a new Agent design with a matched comparison, **Choose & build CAD** sends one request. You can also answer the linked decision in chat. A planning decision can use two distinct `concept_ids` in answer order, suggestion first. They must match the IDs in the saved comparison. An unrelated decision stays open. **Select design** and the MCP command `workflow_focus` only navigate and save the choice.

Checkpoints are intermediate CAD results. Each uses the exact saved pose. The viewer does not interpolate independent positions through a rotation. For motion, use Simulation and check which results are illustrative. The Versions menu lists completed previews. Check **Only V2 messages** on the left to filter by the version on screen. **All messages** restores the conversation, including any older messages saved without a version link. The underlying project history remains shared.

Ask Agent to print or fabricate a saved design. The suggested parts appear together in chat, grouped by identical copies. Click the thumbnails to open **Make**. **All parts** lets you change the selection. **Choose copies** lets you select a subset of a repeated part. The separate **Generated files** list keeps earlier exports.

**Make → My equipment** remembers named printers, bed sizes, shop tools and suppliers across projects on this Mac. Choose a preferred entry and save it. A matching Bambu Studio preset takes priority on first use. A 256 × 256 mm P1S is the starting layout when there is no preset. Select a different printer for each job from the menu in Make. Change the actual nozzle, filament and process in Bambu Studio and refresh Make.

**Make → 3D print → Create centered 3MF** arranges full-scale pieces in rows around the center of the selected rectangular bed. The placement preview uses simplified footprints. Orange marks a known printer exclusion. A custom bed has no machine-specific exclusions. This is a standard, unsliced 3MF. Confirm clearances, supports, height and real printer constraints in your slicer. Desktop MCP exposes `workshop_read`, `workshop_save` and `prepare_make_layout`. Set `export=true` for a local file.

**Make → 3D print → Slice in Bambu Studio** uses compatible, saved local presets. Review the selected pieces before slicing. Outpace checks that the slicer included each selected copy on a single plate. The first-layer diagram comes from the toolpath when outlines are available. Check any warnings and open or save the editable 3MF. No job is sent. Desktop MCP clients can call `prepare_make_plate` with the project, branch, run, revision, selected occurrence IDs in `occurrences` and the current `printer_profile` from `make_guide_read` in `profile`. Select at most 32 distinct copies per plate.

**Make → Order parts** prepares a local supplier packet for one part or a list for the assembly. No orders, payments or uploads take place.

Ask Agent for assembly instructions, or use **Make → Create instructions in chat**. **Assembly** presents the parts for each step in a separate 3D view. Switch between **Exploded** and **Assembled** and drag to rotate. Use the parts menu to isolate a parts-list entry. The step shows the individual copies it needs, including the quantity for that step. The parts list still covers the full assembly. For older guides with repeated parts, generate an updated guide to identify individual copies. This illustration is for identification. Spacing and separation directions do not establish a valid disassembly path. The original CAD, camera and exports remain unchanged. `viewer_context` reports the assembly step and its occurrence IDs. Open checks appear first, with notes and limits available for review.

**Make → Other equipment** works before a guide exists. Click a part in CAD or pick it from the list, then choose a process in **Generate files for…**. On an assembly step, choose from the parts used there. A print step offers **Get 3MF, STL & STEP**. The sliders add optional material, finish and tolerance notes. They describe the request and leave the solid unchanged. **Save…** downloads an individual file or ZIP. **Open with…** lets you choose the receiving application. **Assembly BOM** covers one complete build.

**Agent chat** can also prepare individual downloads in **Generated files**. For example, ask “Give me the selected part as a router file and a dimensioned drawing.” Use **Ask Agent to adapt** for a design change. Check the new editable preview and its fits before applying it or exporting the new version. See [Manufacturing files](manufacturing-files.md) for supported formats, limitations and an MCP example.

**Optional Bambu Studio** lists printable steps. On a print step expand **Optional · Slice in Bambu Studio**. Slicing needs a saved compatible stock machine, process, first filament and bed in Bambu Studio. The guide stays available when a preset changes. Reopen Make to refresh the preview settings. Outpace arranges the exact modeled copies from the step and compares the sliced 3MF with saved settings. Unsaved changes and actual hardware remain unverified. Check orientation, bridges, supports, installed nozzle, material and plate in Bambu Studio. **Show files** reveals the sliced preview (`.gcode.3mf`) and editable project (`.3mf`). No print job is sent.

Desktop MCP clients can pass the project, branch, run, current `guide_id` from `make_guide_read` and one-based `step` to `prepare_print_step`. It writes a local 3MF in `desktop/print-plates` and reports its name, checksum, placement, settings, filament and estimated time. Only the app button opens Bambu Studio.

**Local drafts.** To open a saved design and its chat, call `viewer_files` to list Files, then pass `operation=open`, the design entry ID and the current version. This uses the same action as clicking that row in Files. Pending edits block the switch. Poll the command receipt through `viewer_context`.

The opt-in `mccad.draft_handoff` MCP server can transfer a self-contained preview project after multiple builds and guide generation. It verifies and re-signs the referenced previews and checkpoints locally. Messages and guides travel with the draft. The destination starts a new agent session and keeps existing projects separate.

## Regression checks

Use a disposable workspace and the [native MCP test host](../desktop/tests/user-chat.md). The commands below run from the repository root. Use a separate, empty test folder for the opening screen. The other tests use a saved example project. Keep real customer files outside test directories.

- `python desktop/tests/chat_start_mcp.py "$APP" "$EMPTY" 'I want to build a can opener' --tools` checks New Project, collapsing Projects, switching projects and returning to an unsent draft. Omit `--send` to avoid a model turn.
- `python desktop/tests/navigation_mcp.py "$APP" "$FIXTURE"` checks the desktop registry, every MCP panel and a mismatched branch, then compares the workflow, messages, build guide and CAD run. Use a project open on its current preview in Design with no draft. Add `--clicks` for the 1420 × 925 test host to click every thread twice and open and close each tool panel.
- `python desktop/tests/environment_mcp.py "$APP" "$HOST" "$OUTPUT" --with-cad` uses the EnvironmentCheck host. The two single-solid fixtures test navigation and selection. They do not establish mechanical performance.
- `uv run --no-project --with tree-sitter==0.27.0 --with tree-sitter-swift==0.7.4 python desktop/tests/navigation_inventory.py > navigation.tsv` lists native declarations, controls, automatic handlers, web controls, references and source locations. Columns are file, line, owner, kind, symbol, label and handler excerpt. The inventory includes optional panels and standalone demos. A source entry does not prove reachability or behavior. Dynamic rows, model-generated HTML and OS dialogs require separate interaction tests.

When adding a route, use `OutpaceWorkspace.navigate` and `WorkspacePanel.destination`. Keep a single choice on the canvas and supporting details in the thread. Add a test for both reaching and leaving the view. Ensure switching views leaves the draft, approved revision and unrelated branches intact.
