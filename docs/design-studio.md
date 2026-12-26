# One project, one canvas in Outpace

The sidebar shows Outpace’s version and the active design. Click **Files** for the project list. Click any project thread to return to chat. See the [navigation guide](outpace-navigation.md). A teal highlight marks the open file. Files with the same name have distinct identifiers.

- **Files → New** (⌘N) opens an empty **New Design** with its own chat. Use the sidebar to move between activities without changing projects. Open **More topics** to see all discussions. Use **+ Add** to branch a design.
- **Open CAD…** (⌘O) opens editable projects or imports STEP and STP files. Each STEP has its own saved placement and conversation. Select a part and ask **STEP Chat** for its name, instance ID or dimensions. Chat sees the saved revision and axis-aligned bounds. Pending offsets are separate from saved bounds. Use **Move** and **Check & apply** for placement edits. For a standalone review, choose **… → Review STEP without placement…**.
- **Main design → Design details → New placement copy** creates a separate STEP from a design's verified export. It leaves the original design, feature history and chat intact. You can return to the original by selecting its name under **Designs**. To restore the last STEP after quitting, Outpace looks up its exact ID. It reports a missing file if it cannot find that ID.
- A numbered badge marks changes you have not read. Open the section to see **What changed** and clear that section’s badge. Read state stays on this Mac and is scoped to the project and branch or the individual STEP file.

## Start fresh and restore projects

In Outpace 0.19.32, click the trash icon next to a file or right-click it and choose **Move to Trash**. The confirmation names the file. A design row represents one project branch, with all its tabs and chat. Other branches and separate STEP placements keep their own rows. Moving the active file to Trash opens a blank **New Design**. Finish any running jobs and save or discard a pending STEP move first.

Choose **Files → Start Fresh…** to move every listed entry to Outpace Trash. Check the count and confirm. You get one blank design, a clean canvas and an empty chat. Sign-in, preferences, cached assets and existing data stay on your Mac. This tests a fresh project workspace with the existing app setup. To recover a file, choose **Files → Trash** and click its restore arrow, or use **Restore All**. Select the restored row to reopen it. The new design remains available too.

Moving a file to Outpace Trash is reversible and leaves project content on disk until you explicitly empty it. A client with a known project ID may still read its data. The default workspace is `~/Library/Application Support/McCAD/Workspace/`. Native revisions and generated bundles live in `v2/`, design conversations and briefs in `desktop/`, workflow records in `workflows.sqlite` and uploads in `workflow-files/`. STEP boards and placement chats use `studio/` and `placement-chats/`. A custom STEP storage location or `MCCAD_OUT` can move these paths. Keep the whole workspace together when backing it up.

Choose **Files → Trash → Empty Trash…** to permanently delete the listed local entries. Review the names and confirm on this Mac. This clears project-owned conversations, history, briefs, sketches, inventory, generated CAD, unshared attachments and their PDF text indexes, STEP boards and their last unshared import copies. A main branch with surviving branches is protected. Move the branches together or restore main. A STEP board in a different storage folder requires returning to that folder first.

Original external files, shared references, unattributed legacy files, exports outside the workspace, backups, settings and [engineering libraries](distribution-sharing.md) remain. This operation cannot be undone in Outpace. It does not securely wipe the disk or remove copies held by other people.

With Outpace open, call desktop MCP `viewer_files` with `{"request":{"operation":"list"}}`, or POST `{"operation":"list"}` to `/v2/viewer/files`. This returns the most recently published sidebar snapshot. Read `version` and the exact `library.files[].id` or `library.trash[].id`. For changes, use the following request fields inside the MCP request wrapper or directly in the HTTP body.

| Operation | Required fields besides operation |
| --- | --- |
| `delete` | `version`, `entry`, `confirm: true` |
| `start_fresh` | `version`, `confirm: true` |
| `restore` | `version`, `entry` |
| `restore_all` | `version` |
| `empty_trash` | `version`, `confirm: true` and explicit approval in the Mac confirmation sheet |

Only confirm a change after the user agrees. For Empty Trash, the Mac shows the entries and waits for approval. The receipt can report `awaiting_confirmation`, `running`, `cancelled`, `applied` or `rejected`. A queued response contains the command ID. Poll `viewer_context` with that ID in `command` until the receipt reports applied, cancelled or rejected. List again before another change. The Mac rejects stale targets. To run the isolated Mac regression, set `OUTPACE_TEST_FILES=1` when running `desktop/verify-workspace.sh` with the app path and a fresh absolute output folder.

## Find the right section

| Section | Editable project | Imported STEP assembly |
| --- | --- | --- |
| Design | Brief, references, model inspector and placement copy | Select, lasso and move rigid parts or subassemblies |
| Options | Compare proposals, inspect studies and pick a candidate. Parameter searches need a supported design family. | Pick a part, plane, travel and minimum gap. Screen 440 translations, compare with the original and click a result to preview it. |
| Simulate | Draft a Chat request for supported motion, single-solid stress or thermal analysis. Confirm the inputs and send it. | Preview a move, then choose **Check motion path**. See possible contacts and travel intervals. |
| Checks | Inspect engineering results and open issues | Review destination validation, previous overlaps and blocked edits |
| Electrical | Plan cables and inspect available pin, route and power evidence | Pick one part, choose **Start wire here**, select another and choose **Add wire**. Lines and center distances follow movement. |
| Parts | Quantities, sourcing and available price estimates | Search occurrences and select one in the canvas |
| Make | Export STEP or STL, inspect stock and prepare drawing, CAM and fabrication requests in Chat | Export an individual selected part as STL, track inventory and reveal the last verified moved STEP |
| History | Saved revisions and project activity | Saved placement moves and undo |

A STEP placement copy is a separate file with its own chat. The original native project stays in Files. **Chat** receives a structured snapshot of the visible tab, selection, current view and available preview details when you send. The active editor and project constrain that snapshot. No screenshot is required. Queued follow-ups use the view at dispatch. STEP Chat can inspect saved geometry and discuss a preview. Use the canvas to make placement changes.

### Try the enclosure

[Watch a 48-second walkthrough](../examples/milestones/90-project-workspace.mp4) made from Mac window captures in two test runs. It includes a live ChatGPT answer and a separate undo test.

Open [enclosure.step](../mccad/studio/assets/enclosure.step). Select **lid** from Parts. In Options set XZ, ±25 mm and a 1 mm minimum gap. Click **Explore 440 positions**. In this fixture 42 meet the box gap. The shortest qualifying move is +22.5 mm in Z. Click it, open Simulate and check the path. The five potential contacts include the base and four screws. Ask Chat which tab and part you are looking at, how far the preview moved and whether it is saved.

The grid covers 21 × 21 positions including the unchanged baseline. Ranking minimizes bounding box overlaps, then gap shortfall and travel. The continuous path screen uses the moving group’s outer box against each stationary part’s box. Touching boxes count. A hollow part can trigger a false alarm. Neither result certifies the assembly, its fasteners, or a physically achievable trajectory. **Check & apply** performs a separate solid intersection check at the destination and reopens the exported STEP.

### Make and stock

Use **Make → Export STL for slicer** on saved geometry. If only a full assembly STEP exists, use **Design → New placement copy**, then **Parts** to select just the component you intend to print. The binary STL uses millimetre coordinates. Verify scale, build orientation, wall thickness and supports in your slicer. Wire guide lines are saved in the placement workspace and omitted from STEP and STL. They do not specify physical cable lengths, connectors, bend radii or current ratings.

Inventory compares pieces needed with local counts. Save a blank field to clear the count. Zero means verified empty. A matching vendor and SKU can retain a count within the project and branch. Unidentified native parts use the exact result, and STEP occurrences are grouped by definition on the current board. This is a worksheet, with no automatic reservations, ERP connection or ordering. **Parts** handles supplier estimates. A BOM can separately accept explicit inventory and pack sizes for purchasing.

On a supported native revision, use Make to draft drawing, machining or fabrication requests. Verify missing stock, tool, mounting and machine data before sending. Generating LinuxCNC output requires a supported setup, matching simulation and independent authorization.

When Sparkle finds a compatible signed update, a download arrow appears beside the version. Click it to open the updater. **Outpace → Check for Updates…** starts a manual check. Automatic checks and installation preferences are in **Settings**.

## Explore, select and move parts

Open a STEP from **Files**. Manual selection and placement work locally without model sign-in.

1. Choose **Files → Open CAD…**. Use a self-contained STEP or STP file with distinct solid components. Outpace copies the import to local study storage and caches meshes for later use.
2. **View** (eye, V) is the default. Drag to orbit, Shift-drag or use **Pan** to reposition, and scroll to zoom about the pointer. **Fit** (F) recenters the assembly. **Top**, **Front**, **Right** and **Iso** snap to a standard view. Click a visible part to select the nearest enclosing subassembly when one exists. Click it again or use **Parts** to select one copy. The highlight follows it as you orbit.
3. Use **Lasso** (L) to draw around multiple parts. All visible hits are highlighted, including parts you only grazed. Inspect the five numbered thumbnails and their matching pins. Hover or focus a thumbnail to isolate its highlight. Click a thumbnail or pin, or press 1 through 5. Use the page arrows to see the rest. **Assemblies** comes first for ambiguous loops with matching groups. A selected group includes hidden members. A clear hit on a standalone part stays on that part even when the loop grazes an unrelated group. **Clear** or Escape returns to View.
4. Choose **Move** (M) after a direct click. A clear lasso hit or choosing a result in Lasso switches to Move automatically. Drag an arrow to the new center. The orange dot marks the projected center of the bounding box. The preview shows the world X, Y and Z displacement. Depth stays fixed relative to the view in which you drew the arrow, so an oblique view can change all three world coordinates. For an axis-aligned move, use **Top** (XY), **Front** (XZ) or **Right** (YZ). You can orbit to inspect the preview and use **Redraw arrow** to try another destination.
5. Use **Check & apply** to test the destination against the rest of the assembly. If a collision blocks the move, point somewhere else. Otherwise Studio exports a separate STEP, opens it again and verifies placements before saving a revision. You can cancel the check. Use **Make** to reveal the verified file. Control-Z and Command-Z undo a pending move or the last saved placement when the canvas has focus. Text fields retain text undo.

The viewer draws each occurrence with its own ID into a depth-tested buffer. A loop counts visible pixels inside it and compares the result with each part's visible area, size and center. This works with repeated or unnamed geometry. Outpace sends the projected strokes and visibility counts to the local `studio_chat` MCP tool using `/assembly`. The server returns candidates and a selection token. An arrow is bound to that selection and revision. When you orbit, the server checks the new camera axes and reprojects the selected center before computing the translation. Hidden parts may require a different view. Bodies fused into a single STEP occurrence cannot be selected independently.

Check & apply tests for new or increased solid intersections above a 0.01 mm³ tolerance at the destination. Review mounts, cable reach, working clearances and the path separately. STEP placement does not recover feature history or solve mates.

### Verify one-window navigation

From a source checkout, run `bash desktop/verify-workspace.sh "/Applications/Outpace.app" "$(mktemp -d)/test"` on a Mac. It creates a test-only copy with isolated settings and storage, opens the real KitBot through MCP, tests a selection and an unsent draft across tool changes, imports an enclosure, and resumes the original KitBot. To reuse a local KitBot download, set `OUTPACE_TEST_CACHE` to an existing study's assets directory. The test leaves captures beside its app copy. The test also exercises the options grid, motion screening, wire planning, inventory, selected-part STL, project context, badges and both undo shortcuts. Set OUTPACE_LIVE_CANVAS=1 to ask the connected Codex provider about the example lid. That optional turn sends the example context and uses the signed-in account.

### Recorded 0.19.23 trials

Each row is one independent WebKit test on a fresh study using the same Outpace MCP tools as the live workspace. The automated test user drew two strokes without supplying a part ID. Selection and preview times run from releasing the respective stroke to a captured screen, with geometry loaded. Check and verified STEP times both start at **Check & apply**. Results include UI polling.

| Assembly and gesture | Selection | Preview | Check | Verified STEP |
| --- | ---: | ---: | ---: | ---: |
| 2026 KitBot, wheel 1.22, X +60 mm | 36 ms | 35 ms | 5.18 s | 115.74 s |
| KitBot, signal light 1.180, Y +62 mm | 31 ms | 32 ms | 2.88 s | Blocked |
| KitBot, same light, X −38 mm and Y +62 mm | 33 ms | 35 ms | 2.87 s | 114.59 s |
| Sample enclosure, lid screw 1.8, Z +12 mm | 40 ms | 36 ms | 2.87 s | 2.91 s |

The straight light move overlapped a side plate by 1,032.14 mm³. The original was retained. The other two KitBot trials each moved one occurrence and left 620 unchanged. Check the wheel collars and provide a mount for the relocated light. The enclosure trial lifted a loose screw to exercise the front view.

### Reproduce the circle and arrow trials

Run these from the checkout on a Mac with the preview app. Choose your actual app path. The straight light trial is expected to return a nonzero exit code. Inspect its message before continuing. The CLI accepts a provider argument for chat routing. These local MCP commands do not call the provider.

```sh
app="/Applications/Outpace.app"
export MCCAD_STUDIO_DIR="$HOME/Outpace Studies"
export MCCAD_STUDIO_TIMINGS="$(mktemp -d)"
swiftc -swift-version 5 -parse-as-library desktop/Sources/DesignStudio.swift desktop/measure-arrow.swift -o "$MCCAD_STUDIO_TIMINGS/trial"
"$MCCAD_STUDIO_TIMINGS/trial" "$app" explore 0 "$MCCAD_STUDIO_TIMINGS/explore"
OUTPACE_TEST_COMPACT=1 "$MCCAD_STUDIO_TIMINGS/trial" "$app" explore 0 "$MCCAD_STUDIO_TIMINGS/small"
"$MCCAD_STUDIO_TIMINGS/trial" "$app" wheel 60 "$MCCAD_STUDIO_TIMINGS/wheel"
"$MCCAD_STUDIO_TIMINGS/trial" "$app" light 62 "$MCCAD_STUDIO_TIMINGS/light" || grep 'Move blocked' "$MCCAD_STUDIO_TIMINGS/light/timing.json"
"$MCCAD_STUDIO_TIMINGS/trial" "$app" diagonal 62 "$MCCAD_STUDIO_TIMINGS/diagonal"
"$MCCAD_STUDIO_TIMINGS/trial" "$app" custom 12 "$MCCAD_STUDIO_TIMINGS/enclosure"
printf '%s' '/arrows wheel light diagonal enclosure' | "$app/Contents/MacOS/McCAD" --studio-client arrow_report gpt
swiftc -swift-version 5 -parse-as-library desktop/verify-arrow.swift -o "$MCCAD_STUDIO_TIMINGS/verify"
"$MCCAD_STUDIO_TIMINGS/verify" "$app" "$MCCAD_STUDIO_TIMINGS/bundled-demo"
unset MCCAD_STUDIO_TIMINGS
```

The two explore runs test direct picking, orbit, pan, a preview with depth locked, a crowded lasso, paging, hovering, pin and thumbnail selection, and a compact layout. They save WebKit captures without applying edits. The report command returns a local HTML file and writes `arrow.json` beside it. It verifies the gestures and resulting file hashes against each saved study. The last command checks all 12 views of the replay bundled with the app. The diagonal test adds a fixed −38 mm X offset to the specified Y distance.

## Archived KitBot drivetrain study

The historical workflows below document benchmark recordings and command-line tests. Current releases keep these examples out of the application menus.

1. Use **Storage…** to choose a local study folder. You can choose an attached drive. A new study downloads the pinned [FIRST KitBot](https://www.firstinspires.org/resources/library/frc/kitbot) and the requested vendor STEP files. Old conversations stay in their original folder. Choose that folder again to reopen them. Keep several GB free for imports, exports and previews. The first import and first replay can take several minutes.
2. Select **New Design** and choose the model for the first message. **Model for follow-up edits** defaults to the same selection. Choose a different model there for subsequent messages, including queued reviews. The choice applies at submission and resets to the default when opening another thread. Use an installed, signed-in Codex CLI or Claude Code. The Gemini CLI adapter is experimental and was not used for the recording. Each provider needs the requested model on its account. Live turns use the provider’s allowance and can have costs depending on account settings. There is no automatic model switch or API key fallback.
3. **WCP X2i** fills in an editable request. Send it, then watch the tool activity, rail layout and fit checks. Use **Queue** to send one follow-up before the current answer finishes. The next model turn begins after the reply, even if STEP verification is still underway. **Remove** withdraws queued feedback. **Stop** cancels the current turn, any unpublished export from that turn and waiting feedback. Each numbered button restores a revision. A follow-up branches from there and retains the other revisions. The chat includes up to eight recent turns and the active parameters. Change providers only if you want that provider to receive the recent context.
4. Drag over a part in **Top**, **Front** or **Side**. Click **Marker** to change color. Type a change such as “Move the circled battery 15 mm toward the center and recheck the gap.” Send with Enter. Shift + Enter adds a line. Outpace attaches the view, revision, points, color and approximate part IDs. Marking a projected overlap may identify more than one part. Earlier marks can be restored with their revision.
5. **Switch to REV** requests a vendor change in the same chat. The study supports WCP X2i, WCP X2 and REV MAXSwerve. Width, depth, tube wall, rail cutback and battery placement are editable. A request for an arbitrary robot or unsupported component may require new CAD tools.
6. Watch the export status in chat. The model requests a job tied to the passing revision. The job writes and reopens the frame and full assembly in a separate process. The link only appears after both checks pass. You can switch revisions during this work. If an export fails, use **Retry**. Use the STEP button in a reply to reveal the exported assembly. **Replay** creates the isometric and top images for every saved revision. After rendering, the live view also has **3D** and a rendered top underlay. Choose a second design before Replay to compare two chats. Use the same requests in both for a controlled comparison.

## Move a circled battery

Open a WCP or REV drivebase revision. In **Top**, circle the battery case or its tray with one continuous loop. Use **Move 2 in** or type “Move it two inches.” Pick **toward the frame center**, left, right, up or down. In Top, up and down follow the screen's Y axis. To skip the direction picker, type “Move it two inches toward the frame center.” Other examples include “Slide it left 25 mm” and “Move the battery down 1 inch.”

The local stroke model scores the projected parts against your mark. Outpace parses a short move command and converts units locally. Unclear selections are returned for correction. For other requests, the usual chat model handles design. This shortcut uses a saved revision, a single closed loop and an in-plane translation of the battery assembly. It does not yet move arbitrary components, rotate objects or infer directions from arrows.

The dashed orange box is the starting case. The arrow points to the new center. The first screen is provisional. A write-scoped Outpace MCP worker builds exactly that translation, measures the imported parts and saves a numbered revision. The follow-up model gets inspection and verification tools only. It can flag a mismatch. It cannot change the requested movement. Passing layouts export in the background. To return to the original position, select the prior numbered revision when review finishes.

**Move demo** uses real app captures and switches between two independent WCP layouts. The designer and reviewer exchange roles between runs. The reviewer compares the move with the marked revision after the swerve conversion. The original FIRST STEP uses the factory placement. In the recorded Claude review, that earlier position was flagged as a discrepancy. The WCP conversion had already changed it. The reviewer instructions now distinguish those two references.

| Starting layout and reviewer | Direction prompt after Send | Move after direction | CAD check | Review | STEP ready | Service gap |
|---|---:|---:|---:|---:|---:|---:|
| GPT R3, Claude review | 31 ms | 62 ms | 5.27 s | 19.71 s | 28.97 s | 8.083 → 17.243 mm |
| Claude R5, GPT review | 140 ms | 60 ms | 5.26 s | 18.90 s | 28.50 s | 8.487 → 20.180 mm |

The original click to visible move took 651 and 744 ms, including a scripted pause to choose the direction. Times after direction include the remaining background work in each column independently. The app was open and CAD was cached. These are single observations. Both runs measured 50.8 mm of rigid displacement across 40 imported parts with zero change in height. Each STEP reopened with 430 solids. Clearance here is a static estimate.

### Reproduce the marker test

From the source checkout with both subscriptions signed in, use empty chat names and a new timing directory. Each live run uses both provider allowances.

```sh
app="/Applications/Outpace.app"
export MCCAD_STUDIO_DIR="$HOME/Outpace Studies"
export MCCAD_STUDIO_TIMINGS="$(mktemp -d)"
swiftc -swift-version 5 -parse-as-library desktop/Sources/DesignStudio.swift desktop/measure-move.swift -o "$MCCAD_STUDIO_TIMINGS/test"
OUTPACE_TEST_REVIEWER=claude "$MCCAD_STUDIO_TIMINGS/test" "$app" move-a gpt "$MCCAD_STUDIO_TIMINGS/move-a" &
OUTPACE_TEST_REVIEWER=gpt "$MCCAD_STUDIO_TIMINGS/test" "$app" move-b claude "$MCCAD_STUDIO_TIMINGS/move-b" &
wait
printf '%s' '/moves move-a move-b' | "$app/Contents/MacOS/McCAD" --studio-client move-a gpt
unset MCCAD_STUDIO_TIMINGS
```

The test user selects the WCP template and waits for a passing revision. It draws a real pointer stroke in WebKit and submits the two-inch request through the app. The local report checks the marked turn, pose, measured displacement, clearance, revision, review and exported file hash against the MCP conversation. The report contains screenshots. Review those before sharing.

The small logistic classifier ships as `mccad/studio/ink_model.json`. To reproduce its weights run `python -m mccad.studio.train_ink`. Training uses 16,000 synthetic pairs of strokes and boxes. At the selected threshold, the separate 4,000-pair synthetic set had 3 false accepts and 59 missed matches. These synthetic results do not establish accuracy on real users' handwriting. A second check rejects close ties. The marker model never sends a stroke to an additional provider. The designated reviewer receives the stroke and proposal.

## When you can draw

While the drivetrain study is open, the app keeps a local MCP session connected. For a direct KitBot change naming WCP X2i, WCP X2 or REV MAXSwerve, Studio can display a **Local preview** immediately. It projects the requested modules, battery, rails and bores from packaged measurements of the pinned STEP files. The local layout uses the current frame footprint and battery pose. A REV swap assumes the standard rail cutback. Other requested changes wait for the model. Ambiguous requests and unsupported operations can skip this view.

Drag directly on the provisional layout to start a stroke. The preview ID and parent revision keep it pinned as new CAD arrives. Send the feedback or clear it to return to the live layout. **Show stroke** in chat restores the marked projection. Each chat can hold one queued request. If that slot is full, draw and type now, then send once the next turn starts. Later edits can be handled by a different signed-in model. Outpace sends the marked parameters and approximate hit IDs along with the current design and recent conversation.

The preview has no revision number. Its clearance warning uses projected bounds. Only the model's CAD tool calls create revisions, check actual solids and request exports. First-use imports, a cold window and commands that require arbitrary geometry can take longer.

## First five seconds in 0.19.21

The built-in replay uses two concurrent WebKit test windows and the same WCP and REV templates as the preceding trial. The test clicked **Queue** when the WCP layout first passed. It circled the battery on WCP and a module on REV, then undid each mark after five seconds so both chats received identical text without extra input.

| Request | Model | Layout captured | Marker accepted | First CAD | Static pass | Verified STEP | Attempts / saved |
|---|---|---:|---:|---:|---:|---:|---:|
| WCP X2i | GPT-6.3 Astra | 155 ms | 206 ms | 18.9 s | 30.4 s | 62.2 s | 2 / 2 |
| WCP X2i | Claude Opus 5.5 | 155 ms | 206 ms | 23.3 s | 55.5 s | 89.8 s | 3 / 3 |
| REV MAXSwerve | GPT-6.3 Astra | 149 ms | 200 ms | 38.1 s | 38.1 s | 77.9 s | 1 / 1 |
| REV MAXSwerve | Claude Opus 5.5 | 150 ms | 201 ms | 42.8 s | 42.8 s | 76.8 s | 2 / 1 |

All elapsed times start at Send or Queue in an open Studio with cached CAD. The layout time uses the first captured frame of the changed view. Ink time is the first successful marker hit, followed by visible ink in a captured frame by 218 ms. Later revision and file times come from polling Studio. Each result is one observation. REV includes 15.5 s and 17.7 s in the queue, respectively. Claude's first REV attempt hit a kernel error at a rail end. Its second attempt saved a passing revision. Both models rotated the battery 90° and changed from 40 to 24 bores on REV. Both REV layouts have 8.087 mm nominal service clearance against the 8 mm target.

A separate handoff test queued a marked question for Claude 1.55 s after GPT received the initial WCP request. Claude used the first preview and latest checked parameters to report a 93.2 mm displacement, 90° rotation and 10.08 mm service gap. The question waited 53.0 s in the queue. The reviewer used only inspection. One stray pointer trail was ignored by the reviewer. The shipped marker isolates pointer IDs, tested on the saved chat.

## Earlier KitBot demo in 0.19.20

Each model received the same two user messages without geometry parameters, manual drawings or intermediate hints. Each began from the 621-occurrence 2026 KitBot assembly. Outpace supplied searchable occurrences, exact part measurements and vendor interface data through its local MCP tools. The models selected the edits. Outpace generated the rails, positioned imported assemblies, checked each revision and reopened the STEP files. No browser relay participated in these runs.

### Earlier timing from Send or Queue

Two concurrent app windows used the same prompts and models as the prior foreground trial. A WebKit test user activated the templates in the packaged Studio. It pressed Queue when the first passing WCP layout appeared. The driver observed the live interface approximately every 110 ms, captured each visible revision and waited for both verified STEP files. This run used cached STEP imports. Opening the window and preparing the initial cache are excluded.

| Request | Model | First editable view | First passing layout | Reply in chat | Verified file visible | Attempts / saved |
|---|---|---:|---:|---:|---:|---:|
| WCP X2i | GPT-6.3 Astra | 21.5 s | 32.6 s | 46.1 s | 79.1 s | 2 / 2 |
| WCP X2i | Claude Opus 5.5 | 26.6 s | 73.6 s | 84.7 s | 123.5 s | 4 / 4 |
| REV MAXSwerve | GPT-6.3 Astra | 36.8 s | 36.8 s | 48.0 s | 108.7 s | 1 / 1 |
| REV MAXSwerve | Claude Opus 5.5 | 60.8 s | 60.8 s | 77.4 s | 126.7 s | 4 / 1 |

First view means the 2D projection, checks, marker and feedback controls were available together. Rendered images in Replay are produced later. The second row for each model starts at the Queue click, so the times overlap the first row. From that click to the next model turn, 13.4 s elapsed for GPT and 10.9 s for Claude. Of that, 9.9 s and 7.0 s respectively were in the server queue. From the first click to both files ready took 141.3 s for GPT and 200.3 s for Claude.

The original measurement counted server acceptance through model response. On that basis the first request changed from 87.857 to 42.406 seconds for GPT and from 148.111 to 80.952 seconds for Opus. The second changed from 81.179 to 34.162 seconds for GPT and from 89.234 to 66.075 seconds for Opus. The original model waited for file readback. The new turn returns once the model has replied. Each figure is one observation. Model tool choices, queueing and machine load varied. End-to-end file delivery can take longer with background work.

Both first attempts failed with the original battery position. GPT rotated the tray 90° at the second attempt. Opus tried two intermediate positions before rotating the tray at the fourth. The WCP service gaps were 8.003 and 8.087 mm, respectively. For REV, Opus got three kernel errors before producing a saved layout. Both models kept the battery, changed 40 bores to 24 and cut the rail ends back 88.9 mm. The resulting service gaps were 8.007 and 8.087 mm. These results leave almost no margin above the nominal 8 mm gate. Reference hardware includes the [WCP X2i](https://wcproducts.info/files/frc/drawings/Web-WCP-1702%20-%20Swerve%20X2i%20%28Tube%20Mount%29.pdf) and [REV MAXSwerve](https://www.revrobotics.com/rev-21-3005/).

## Scope of the checks

The STEP contains the drilled replacement frame, four full module instances and the original battery group as a space reservation. The rest of the robot is outside the exported study. This is a static layout. The fit checks cover footprint, projected mounting axes, ground and top limits, the tray inside the rails, the downward service corridor, static module-to-rail interference and in-memory frame validity. The service check uses axis-aligned part bounds and an 8 mm target. The exact solid test reuses opposite-corner symmetry and counts overlaps above 0.01 mm³. The background job checks four valid frame solids on readback and compares the complete assembly solid count. These are engineering assumptions for this exercise.

Provide battery support and retention, establish fastener engagement, validate structural loads, steering sweep and tolerances, and integrate upper mechanisms, bumpers and wiring before fabrication. Battery removal underneath needs access below the chassis. A clear path through a level frame does not establish floor clearance for a full removal or performance on ramps.

## Same chat over MCP

The Mac interface and command-line client both invoke local stdio `studio_chat`, `studio_history` and `studio_control`. A model has a separate, turn-scoped Outpace connection for `inspect_cad`, `revise_design`, `verify_mounts` and `export_design`. Each message permits up to six CAD revisions and 40 tool requests. A completed chat cannot edit the geometry again. A pending background job can only attach its receipt to its originating revision. A cancelled job cannot publish a new receipt. Set `background` to true for fast acceptance and read the provisional layout from the latest turn or queued request in `studio_history`. The default blocking call remains available. For a preview annotation use its key in `ink[].preview` and its parent in `ink[].revision`. Set the optional message field `queue` to true to allow a follow-up during a turn. The actions `unqueue` and `retry` on `studio_control` withdraw feedback and retry a failed revision export. Model inputs can include user messages, annotations, project measurements and tool results. Use only data you can share with the selected provider. Conversations and generated reports contain the messages and tool receipts. Review them before sharing.

```sh
app="/Applications/Outpace.app/Contents/MacOS/McCAD"
export MCCAD_STUDIO_DIR="$HOME/Outpace Studies"
printf '%s' 'Inspect the KitBot. What are the frame dimensions?' | "$app" --studio-client trial gpt
"$app" --studio-client trial history
printf '%s' '/compare trial' | "$app" --studio-client trial gpt
```

`/compare` and `/movie` run locally in the same chat endpoint without opening a provider session. Supply one to three thread IDs separated by spaces. The movie command uses the Mac app and writes a 24-second MP4 beside the standalone HTML. In source, use `python -m mccad.studio.client` in place of the executable and `--studio-client`. Set `MCCAD_STUDIO_MOVIE_BIN` to the Mac executable for movie export from source. For an annotation, send JSON with `--packet` containing `text` and `ink`. See the `Message` and `Stroke` schema in `mccad/studio/session.py`.

## Build and verify

Use `desktop/build-mac.sh` for a complete Mac application. The local preview staging script requires a disposable bundle with the Outpace engine runtime. The studio assets and recorded demo ship in `mccad/studio`. Raw vendor STEP files are fetched and hash-checked for live work.

Run `python -m pytest -q tests/test_studio.py tests/test_studio_arrow.py tests/test_kitbot.py`. To test the WebKit marker over a rendered thread in a local study, build `swiftc -swift-version 5 -parse-as-library desktop/Sources/DesignStudio.swift desktop/verify-studio.swift -o /tmp/verify-studio`, then run `/tmp/verify-studio "/Applications/Outpace.app" trial /tmp/view.png` with `MCCAD_STUDIO_DIR` pointing to that study. The UI check reads history through the app and creates an unsent local marker. It requires an existing exported revision. It also checks that a second pointer cannot corrupt an active stroke and that saved preview marks can be restored. The inspection-only example above does not generate one.

## Reproduce the timed test

Compile the test user from the source checkout. Use new conversation names and an empty capture directory. The two live runs consume the selected provider allowances. The replay is local.

```sh
app="/Applications/Outpace.app"
export MCCAD_STUDIO_DIR="$HOME/Outpace Studies"
export MCCAD_STUDIO_TIMINGS="$(mktemp -d)"
swiftc -swift-version 5 -parse-as-library desktop/Sources/DesignStudio.swift desktop/measure-studio.swift -o "$MCCAD_STUDIO_TIMINGS/trial"
"$MCCAD_STUDIO_TIMINGS/trial" "$app" test-gpt gpt "$MCCAD_STUDIO_TIMINGS/test-gpt" &
"$MCCAD_STUDIO_TIMINGS/trial" "$app" test-opus claude "$MCCAD_STUDIO_TIMINGS/test-opus" &
wait
printf '%s' '/first5 test-gpt test-opus' | "$app/Contents/MacOS/McCAD" --studio-client test-gpt gpt
# Optional full geometry replay
printf '%s' '/movie test-gpt test-opus' | "$app/Contents/MacOS/McCAD" --studio-client test-gpt gpt
```

The test driver saves only the app view, click times, output state and submission text. The report checks the recorded prompts, turn IDs and export IDs before including timing data. Clear `MCCAD_STUDIO_TIMINGS` when finished. The executable, MCP names, data folder and project extension keep the Outpace names for compatibility.

For a separate live cross-model review, run the following after compiling the test user. The question includes an actual marker stroke on the battery. This conversation is excluded from the paired timing report.

```sh
OUTPACE_TEST_REVIEWER=claude "$MCCAD_STUDIO_TIMINGS/trial" "$app" test-review gpt "$MCCAD_STUDIO_TIMINGS/test-review"
unset MCCAD_STUDIO_TIMINGS
```

The `/first5` command verifies two completed timing captures against their corresponding MCP conversations. It produces an offline HTML comparison, a JSON receipt and a 10-second movie in the Mac app. Captures begin with each first layout. The `/catalog` command rebuilds component projections and measurements under the study folder's `catalog` directory. Maintainers can review those eight PNG and JSON files, copy them into `mccad/studio/assets` and rebuild the app. The shipped app reads its bundled catalog.

## Verifying the Mac window

Use a separate output directory for each run. The window test copies the app and creates an isolated workspace. It captures the Mac window and the STEP canvas, checks selection, creates a new file, switches back, imports a second STEP and reopens the original on restart.

```sh
bash desktop/verify-workspace.sh /path/to/Outpace.app /tmp/outpace-workspace-check
python desktop/verify-updates.py
```

Set `OUTPACE_TEST_CACHE` to an existing Studio assets directory to reuse the cached KitBot. The optional `OUTPACE_LIVE_STEP_CHAT=1` test sends one question about a selected KitBot part through the configured Codex account. The updater test uses a temporary key, a local signed feed and a test-only bundle. It checks button visibility and the start of an interactive update check. It does not install an archive.

For an MCP client, `desktop_context` reports the displayed editor. For a STEP, `viewport.placement` includes the board thread, source hash, saved revision and selected occurrence when present. The STEP chat turn exposes only `placement_inspect`, pinned to these identifiers. It fails if the saved revision or source changes.
