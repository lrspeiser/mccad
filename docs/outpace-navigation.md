# Getting around Outpace

**Start in CAD Chat.** Press ⌘N and describe what you want to build. Use **Files & tools** to open the project list. **Chat + CAD** closes the tools and returns to the conversation. Choose **Versions** in chat to view another saved CAD preview in the same conversation. **Return to current** leaves a historical preview.

| What you want to do | Where to go | MCP panel |
| --- | --- | --- |
| Switch project or manage Trash | Files & tools → Files | `files` or `library` |
| Review use, priorities and limits | Environment | `environment` or `brief` |
| Compare alternatives | Options → Choose & build CAD, Select design or Open design | `options` |
| See the design | Design. The workspace … menu also has Design details | `design` |
| Play concept motion | Simulate. For engineering requests use … → Simulation tools | `simulate` |
| Review evidence and open issues | Checks | `checks` |
| Inspect wiring and power | Electrical | `electrical` |
| Compare production routes and cost | Parts | `parts` |
| Shop, make and assemble | Make opens the guide in chat when a completed preview is available | `make` |
| Get files and fabrication tools | Exports in the guide or workspace … menu | `exports` |
| Inspect saved changes | History | `history` |

**Opening STEP.** ⌘O opens the placement workspace. The workspace … menu also offers a standalone review and a specialized opening inspection. The inspection uses a local copy of the priorities. **Back to CAD Chat** closes the inspection. Creating or approving a repair is a separate decision.

**Using MCP.** Call `workflow_focus` with the active project, branch and panel. Poll the exact command receipt with `viewer_context` until applied or rejected. Export tools report `panel=make` and `details=true`. Before 0.19.54 the name `files` opened Make. Change older integrations that need output files to `exports`. The stored activity type `files` still describes output files. STEP placements have their own panel set and no Environment.

## Design decisions and versions

For a new Agent design with a matched comparison, **Choose & build CAD** sends one request. You can also answer the linked decision in chat. A planning decision can use two distinct `concept_ids` in answer order, suggestion first. They must match the IDs in the saved comparison. An unrelated decision stays open. **Select design** and the MCP command `workflow_focus` only navigate and save the choice.

Checkpoints are intermediate CAD results. Each uses the exact saved pose. The viewer does not interpolate independent positions through a rotation. For motion, use Simulate and check which results are illustrative. The Versions menu lists completed previews. When multiple versions exist, the chat filters messages and illustrations linked to the one on screen. **All messages** restores the conversation, including any older messages saved without a version link. The underlying project history remains shared.

**Make → Start assembly** presents the parts for each step in a separate 3D view. Switch between **Exploded** and **Assembled** and drag to rotate. Use the parts menu to isolate a parts-list entry. The step shows the individual copies it needs, including the quantity for that step. The parts list still covers the full assembly. For older guides with repeated parts, generate an updated guide to identify individual copies. This illustration is for identification. Spacing and separation directions do not establish a valid disassembly path. The original CAD, camera and exports remain unchanged. `viewer_context` reports the assembly step and its occurrence IDs. Open checks appear first, with notes and limits available for review.

**3D printing.** Make and the local slicer share the saved Bambu Studio machine, process and first filament preset. Save compatible stock profiles in Bambu Studio, then reopen Make. A changed profile prompts you to refresh the guide. Print steps and copied directions include nozzle, layer height, walls, infill and support settings. Unsaved overrides and physical printer configuration are outside the saved profile.

**Make → Open in Bambu Studio** lists printable steps. Pick one to open it, or click **Open in Bambu Studio** on the assembly step. A single printable step opens directly. Outpace uses the exact modeled copies to make in that step. It puts the largest flat axis-aligned exterior face down at full scale, arranges the parts locally and checks the sliced 3MF against the saved presets and build surface. Check orientation, bridges, support, installed nozzle, material and plate in Bambu Studio before you print. Use **Show files** to find the sliced preview (`.gcode.3mf`) and the matching editable project (`.3mf`). Editing requires slicing again. No print job is sent.

Desktop MCP clients can pass the project, branch, run, current `guide_id` from `make_guide_read` and one-based `step` to `prepare_print_step`. It writes a local 3MF in `desktop/print-plates` and reports its name, checksum, placement, settings, filament and estimated time. Only the app button opens Bambu Studio.

**Local drafts.** To open a saved design and its chat, call `viewer_files` to list Files, then pass `operation=open`, the design entry ID and the current version. This uses the same action as clicking that row in Files. Pending edits block the switch. Poll the command receipt through `viewer_context`.

The opt-in `mccad.draft_handoff` MCP server can transfer a self-contained preview project after multiple builds and guide generation. It verifies and re-signs the referenced previews and checkpoints locally. Messages and guides travel with the draft. The destination starts a new agent session and keeps existing projects separate.

## Regression checks

Use a disposable workspace and the [native MCP test host](../desktop/tests/user-chat.md). The commands below run from the repository root. Use a separate, empty test folder for the opening screen. The other tests use a saved example project. Keep real customer files outside test directories.

- `python desktop/tests/chat_start_mcp.py "$APP" "$EMPTY" 'I want to build a can opener' --tools` checks New Design, Rank goals, STEP inspection, Files and return with a draft. Omit `--send` to avoid a model turn.
- `python desktop/tests/navigation_mcp.py "$APP" "$FIXTURE"` checks the desktop registry, every MCP panel and a mismatched branch, then compares the workflow, messages, build guide and CAD run. Use a single-preview project with a guide and no saved motion. Add `--clicks` for the 1420 × 925 desk sign fixture with two file rows, the active row second, and unverified checks.
- `python desktop/tests/environment_mcp.py "$APP" "$HOST" "$OUTPUT" --with-cad` uses the EnvironmentCheck host. The two single-solid fixtures test navigation and selection. They do not establish mechanical performance.
- `uv run --no-project --with tree-sitter==0.27.0 --with tree-sitter-swift==0.7.4 python desktop/tests/navigation_inventory.py > navigation.tsv` lists native declarations, controls, automatic handlers, web controls, references and source locations. Columns are file, line, owner, kind, symbol, label and handler excerpt. The inventory includes optional panels and standalone demos. A source entry does not prove reachability or behavior. Dynamic rows, model-generated HTML and OS dialogs require separate interaction tests.

When adding a route, use `OutpaceWorkspace.navigate` and `WorkspacePanel.destination`. Keep a single choice on the canvas and supporting details in the drawer. Add a test for both reaching and leaving the view. Ensure switching views leaves the draft, approved revision and unrelated branches intact.
