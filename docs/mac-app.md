# Outpace for Mac

Outpace for Mac is a native review window for the local CAD engine and an MCP-capable chat client. Install one app on an Apple silicon Mac. The app bundles the Rust model compiler, Python, OCCT/CadQuery, MuJoCo, structural meshing and solver tools, and the MCP server. The included robot designs work offline. The vendor-detail option uses the separately pinned WCP STEP.

## Connect chat

Choose **ChatGPT**, **Claude** or **Gemini** and verify your own installed client. Then type a request in Outpace. To continue from another app, [connect it to the same project](connect-agent.md). Use **Projects → … → Connect agent…** to change the connection later.

## Start with a drawing or manual

Choose **+ New** and switch to **Drawing**. Use the pen, lines, boxes and ovals. Choose **Dimensions** to build a dimensioned solid, or **Generate with chat** for an interpretation of your drawing and notes. Edit a teal dimension and press Return, inspect the new views and choose **Apply this option** to save the revision. Switch back to **3D CAD** to inspect it. STEP assemblies support **Save markup** with read-only overall spans. [Drawing guide and examples](sketch-chat.md)

Use the paperclip under chat → **Attach reference…** to add a PDF. Ask about a page or rule. The app runs OCR on pages without embedded text and reports blank pages separately. [Document limits and page search](sketch-chat.md#search-a-reference-document)

## Inspect an unfamiliar assembly

An agent can [identify geometric patterns](mechanisms.md), make a dimensioned video and open the isolated bodies with `viewer_open`. The model retains its original placements.

## Share a native project

Select **Share → Continue with GitHub** to create a private project. Use **Files → Shared with me** on a second Mac. Verify and approve that Mac, then sync. Distributed studies are a separate opt-in. [Sharing, device approval and compute](distribution-sharing.md#share-a-native-project-in-outpace-01935)

Choose **Make → Save editable project…** while viewing an accepted native revision. The .mccad file carries editable source and ancestry. Open it through **Open CAD** to rebuild the viewer and STEP files in another workspace. [Portable project guide](portable-projects.md)

## Delete and restore

Use the trash icon on a file to move that project and its local tabs to Trash. Outpace selects a remaining design or shows **No design open**. It does not create a replacement. Open **Trash** to restore the project or use **Empty Trash** for permanent local removal. Copies already shared with others or stored in GitHub remain. **Start Fresh** is the separate action that moves all files to Trash and opens one blank design.

## Work in CAD Chat

Choose **+ New**. Outpace adds **New Project**, clears the viewport, and opens its chat. The first checked CAD preview supplies the design name. Click a project to reopen its CAD and local conversation. Outpace remembers the last viewed option and checks its project, branch, base and revision before reopening it with a **Preview** label. Viewing a draft leaves the accepted design in History.

Your messages appear beside the CAD view. Outpace replies and agent updates appear on the left. Right-click a message to copy it, or choose **Edit and resend…** on one of yours when the composer is empty. Review the text and press Return to send it. Shift-Return starts a new line. Old agent activity without timestamps appears above the conversation.

While Outpace works, the strip above the composer shows elapsed time, the current operation and completed or failed tool calls. Its dots stay still with Reduce Motion. You can scroll back without losing the strip. A saved brief, a preview and an accepted revision are separate outcomes. **Stop** ends the turn and leaves an entry in the conversation. **Review open checks** opens Options, where **Requirement checks** expands the evidence for each draft. The **Checks** section shows the assembly fit for the model in view.

While a turn is running, press Return to **Queue** a follow-up. Expand the queue to pause, edit or remove messages. **Stop** pauses remaining messages until you choose **Resume**. Choose a model beside **CAD Chat** for the next turn. [Compare measured response times and learn how queued turns use your design](engineering-review.md)

Open **Project → Checks** to compare the viewed option with its predecessor. Expand **Calculations** for the evidence and limits. **Project → Electrical** shows planned cables, proposed CAN addresses and saved DC power cases where available. Reopen retained fit failures in **History**.

When an older conversation lacks a revision, Chat checks the project's branch head. If a viewed result is supplied it must belong to that project, branch and accepted revision. Chat preserves an explicitly selected revision or working candidate. If the view is stale, return to the current revision in **History** before editing. [Example of a recovered X2i edit and its measurement limits](x2i-workspace-qualification.md#low-profile-follow-up)

**ChatGPT via Codex** uses the official Codex CLI and its existing ChatGPT sign-in. Install Codex or ChatGPT for Mac and sign into Codex first. Sends use the account's plan and share your brief, recent conversation and scoped CAD tool results with OpenAI. The app checks for ChatGPT sign-in before using this engine. [Codex installation](https://developers.openai.com/codex/quickstart) · [Chat provider status](chat-providers.md)

Try a brief such as:

> Design an 80 × 45 × 8 mm aluminum plate with a centered 6 mm through-hole.

With **Follow agent** on, the viewer shows the agent’s working CAD as it is generated. Chat records wireframes, placement changes, measured overlaps and fit checks. Use **View** to revisit a checkpoint. When an option is ready, **View** opens its checked preview. **Apply** accepts the signed preview, saves an editable revision and opens the checked STEP and GLB result. **Show STEP** verifies the file and selects it in Finder. **Attach opened design** sets the current native revision and selected occurrence as the context for a follow-up.

Press Return to send and Shift-Return to add a line. The composer scrolls to follow the cursor in long drafts. Use **Transcript → Copy chat** for the whole conversation or **Select chat text…** to copy across several messages. Errors have a **Copy error** button. **Show trace** reveals a local JSONL file for the latest request. It records the provider, project and base revision, CAD tool outcomes, preview IDs, and apply and export events. The conversation itself stays in the separate local chat history. Trace files omit prompts and account credentials.

For a precise change, ask for the edit directly. When an open decision affects how the design works or is made, CAD Chat gives each question its own answer area. Click a recommended or alternative answer, or type directly into **Type your own answer**. Choose **Send answers** to reply to the set. Open **Project → Brief** for notes, references, and the requirements the agent has recorded. Outpace saves the brief and conversation for each local project and branch.

Ask Chat for up to six variants. **Project → Options** shows the current CAD alternatives with thumbnails, modeled mass, fit and requirement results, and stated tradeoffs. An approach awaiting geometry is marked **Concept · CAD pending**. View an option there and apply it in Chat if its checks allow it. When Chat produces new options, earlier runs remain available in History. A conversation that produces no new CAD leaves the current options available.

## Connect your chat

Choose **Projects → … → Connect agent…**. Select Codex, Claude Code or Gemini and copy the setup instructions into your client. For a manual connection, copy the command or open **Other MCP clients** for JSON. [Connect, test or remove the local server](connect-agent.md). Outpace’s built-in chat uses Codex. External chat stays in the client you selected.

An [opt-in ChatGPT plan pilot](chat-providers.md#try-the-private-local-chatgpt-pilot) adds browser sign-in and plan-backed model selection for an eligible local build. Live account verification remains open. The [primary CAD roadmap](roadmap.md) covers the viewer and editor features needed for daily use.

The engine and viewer share the same Outpace workspace under `~/Library/Application Support/McCAD/Workspace`. A local MCP session can use `desktop_present` to bring a signed viewer bundle forward and highlight specific occurrences. Use `desktop_context` to read the user's selection, translation and possible overlap candidates. The MCP configuration includes the installed app path. Copy the configuration again after moving the app.

Try this prompt once the client is connected.

> Build a WCP X2 cargo robot for a 240 × 160 × 110 mm case weighing 4 kg. Compare a light platform with one limited to 0.35 mm sag. Present both versions in Outpace and highlight the payload platform.

The agent can publish alternatives as revisions or as separate projects. Use **Files** to switch between native models and STEP placements.

## Project sidebar

Use the [left sidebar](design-studio.md) to review the brief, compare options, inspect checks, refresh parts and cost, open CAD and shop files, or revisit History. The workspace keeps one viewer and one CAD Chat. Agent messages can link directly to a section and a signed result. Use **More workspace actions** for follow-agent settings, the detailed Inspector, and external-agent setup.

**Design** displays the project's notes, references and requirements. Ask Chat to update the brief or refresh the engineering review. Attach PDF, DOCX, plain text, Markdown, PNG, or JPEG from the paperclip in Chat. Attach a clearer page image if OCR cannot read the original. ChatGPT via Codex can use the saved notes, extracted text, and images in a normal Chat turn. The agent starts from provisional CAD and shows one design question after a draft exists. Answer it directly or keep discussing the design.

**Options** and **Checks** bind results to revisions. **Parts & cost** recalculates quantities on the visible CAD result and refreshes supported WCP SKUs from exact storefront matches. Unpriced lines and observed prices remain visible alongside supplier links. **Files** holds recognized STEP, drawing, BOM, and fabrication files. Review release blockers before relying on shop output.

**History** shows Chat messages, named checkpoints, concepts with built previews, brief changes, decisions, agent activity, and the accepted revision chain. Open a step to inspect its CAD with the active branch head intact. **Draft restore in Chat** puts a restore request in the composer. Send it, review the preview, and select **Apply restore** in Chat to create a new revision with the old CAD. **Restore brief in Chat** restores the notes from a saved brief update. The conversation and the rest of the project history stay available. For older entries, dates are shown when the underlying records have them.

[WCP X2i workspace and qualification notes](x2i-workspace-qualification.md)

## Reconstruct and compare

In **Design**, choose **Draw part** or attach a PNG or JPEG and click **Build CAD**. Choose flat, turned or two-view reconstruction. In **Checks**, inspect the original silhouette against the reopened STEP before saving. **Compare fitted robots** uses saved native swerve revisions. **Compare robots in Chat** accepts a custom mission and geometry description. [Follow the illustrated examples](vision-and-robots.md) for assumptions, steps and files.

## Use the same workflow from MCP or HTTP

An agent can run the design loop without opening the Mac window. Use the app executable with `--mcp` for stdio MCP. For local HTTP, set `MCCAD_TOKEN` and launch it with `--api`. Send the token as a bearer credential to `http://127.0.0.1:8765`. The same HTTP routes work with the source service. [OpenAPI schema](openapi.json)

| Action | MCP tool | HTTP POST route |
| --- | --- | --- |
| Create and reopen a project | `project_create`, `project_open` | `/v2/projects/create`, `/v2/projects/open` |
| Trace an image or closed drawing | `image_trace` | `/v2/picture/trace` |
| Build and check a picture preview | `image_to_cad` | `/v2/picture/preview` |
| Discover robot inputs | `robot_inputs` | `/v2/robots/inputs` |
| Compare parent designs and swaps | `robot_compare` | `/v2/robots/compare` |
| Stage an editable native hybrid | `robot_hybrid_preview` | `/v2/robots/hybrid` |
| Set or answer a design decision | `workflow_decision` | `/v2/workflow/decision` |
| Append an external agent update | `workflow_activity_append` | `/v2/workflow/activity` |
| Read joined project history | `project_timeline` | `/v2/projects/timeline` |
| Focus a native project panel | `workflow_focus` | `/v2/workflow/focus` |
| Refresh priced parts for a signed result | `project_parts` | `/v2/parts/estimate` |
| Read saved project chats and drafts | `project_chat_list`, `project_chat_read` | `/v2/projects/chat/list`, `/v2/projects/chat/read` |
| Build a wireframe, placement or fit checkpoint | `design_iteration_preview` | `/v2/design/checkpoints/preview` |
| Read exact source, fit evidence and placements | `design_preview_read` | `/v2/design/preview/read` |
| Check a proposed final design | `design_review_preview` | `/v2/design/review/preview` |
| Apply a passing final design | `change_commit` | `/v2/changes/commit` |
| List or fetch native source, STEP, GLB and wireframe artifacts | `artifact_manifest`, `artifact_read` | `/v2/artifacts/manifest`, `/v2/artifact` |
| Drive an open Mac viewer | `viewer_open`, `viewer_set_view`, `viewer_context` | `/v2/viewer/open`, `/v2/viewer/style`, `/v2/viewer/context` |

Pass the previous checkpoint’s signed handle to capture the change in each occurrence’s placement. Checkpoints leave the project head untouched. Only a passing final preview can be applied. Viewer commands are optional and acknowledge asynchronously when a Mac viewer is open.

## Automatic updates

Automatic updates are available in Mac pilot builds 0.19.2 and later. Outpace checks the signed release feed at launch and hourly while its window is open. It downloads updates in the background and installs them when you quit. Use **Outpace → Check for Updates…** for an immediate check, or **Outpace → Settings** to change automatic checks and installs. Projects and chat history live in the separate workspace under Application Support.

The signing Mac publishes a notarized ZIP to GitHub Releases and a signed [appcast](../desktop/updates/appcast.xml) to the repository. Sparkle checks the feed and archive signatures with a public key embedded in Outpace. The private update key stays in Keychain under the Sparkle account `com.mccad.desktop`. [Sparkle update publishing](https://sparkle-project.org/documentation/publishing/)

### Publish from the signing Mac

Use the release command from a clean checkout at the tip of `origin/main`. Sign in to GitHub CLI and Vercel CLI with release access. Keep the Apple notary profile and Sparkle key in Keychain. Put the linked **outpace-cad** project’s `.vercel/project.json` in `~/Library/Application Support/Outpace Publisher/project.json` or specify its path with `--link`. Only the project and organization IDs are used. The publisher uses a local Vercel CLI if present. To install the tested version separately from your global CLI, run `npm install --prefix "$HOME/Library/Application Support/Outpace Publisher/tools" --ignore-scripts --save-exact vercel@69.2.0` once.

Bump both version fields in `desktop/Info.plist`, commit the source and build the Developer ID signed app. Save reviewed public notes outside the checkout. Run with Python 3.11 or newer.

```sh
python3 desktop/mac_release.py /path/to/private-release-dir --app /path/to/Outpace.app --notes /path/to/notes.md --publish
```

The command notarizes the app, verifies the final ZIP, checks the shipped engine against the source and signs the Sparkle feed. It stages the website without changing domains, downloads and verifies the GitHub draft, publishes the release, then checks the anonymous download before promoting the site and pushing the README, website and signed feed together. It verifies plain and compressed responses for both update feeds (including the original URL used by 0.19.35), the README and both site addresses. The Mac updater requests compressed data. Public caches can take several minutes to agree.

- Omit `--app` to reuse an already notarized `Outpace.zip` and its checksum in the specified directory. Omit `--publish` for local preflight only. Supplying `--app` still submits to Apple.
- Pass `--source <original-build-sha>` to pin the tag when publishing an earlier build with unchanged app sources. Keep that SHA if resuming a partial release. The command refuses to replace public assets or retag a different commit.
- Use `--verify-only` without `--app` to verify the existing release against its local archive. If a push was interrupted, check the release commit and remote state first. Preserve any concurrent changes to main.
- For a major update, test the original signed app in an isolated workspace using **Outpace → Check for Updates…**. Verify its installed build and signature after relaunch. `python3 desktop/verify-updates.py` separately checks signed feed selection and rejection with disposable keys.

## Read an assembly step

Each generated step can name its tools and gauges. The guide collects them under Tools & supplies and includes them in the copied guide. **By hand** is an explicit choice. Older steps without a tool list say so.

For a straight insertion the step can specify the starting face in the original CAD coordinates. The illustrated part starts on that side. The arrow is a planned approach. It does not prove clearance throughout the move. If the approach is uncertain, use **In place** for the final pose. Exploded spacing alone cannot determine which side a bolt enters from. Confirm tool access and fit before assembly.

## Inspect a revision

Use the viewport's **View** menu to show the CAD edges of a selected occurrence on an accepted native revision. Click an edge to identify it and use **Attach opened design** to give CAD Chat that reference. On the locator plate, the circular edge displays its measured diameter. **Part colors** can color each occurrence or group occurrences connected by recorded mates. **Scale reference** places a reference card or a standing figure beside the model in the viewer. The reference stays outside the project CAD and STEP export.

Drag the model to orbit, scroll to zoom and click a body or its occurrence in the sidebar. The Inspector shows signed design checks and model feature order. Open **Parts & cost** in the project drawer for supplier quantities. Use **Open CAD** to install a local STEP, IGES or BREP through the bundled importer. Supplier links open the store in your browser.

Translate or hide a selected occurrence to inspect service space. The viewer colors bounding-box candidates in orange and the selection in cyan. Click **Copy change** to give your agent the precise occurrence and CAD-axis offsets. The viewer move is a reversible preview. The agent can use existing Outpace tools to check the exact geometry and publish a new revision. Physical validation stays part of the engineering review.

## Recorded pilot

The pilot test generated a robot through the bundled MCP server and opened it in the app. Moving the cargo 155 mm down in the viewport flagged the battery and its two restraints. The packaged CAD engine confirmed all three interferences in an exact STEP preview. The agent read the viewer state through MCP and published a stiffer platform in the same project. The window opened the new revision and showed 0.209 mm predicted deck sag. The packaged importer also opened the independent optical locator STEP fixture.

## Build and sign

Use an Apple silicon Mac with Xcode command line tools, Rust and uv. The builder resolves the locked runtime and packages it alongside the app. Provide your Developer ID identity through the environment for a distribution-style signature. Code signing keys stay in the system Keychain. [Apple signing guidance](https://developer.apple.com/documentation/xcode/creating-distribution-signed-code-for-the-mac/) · [uv managed Python](https://docs.astral.sh/uv/guides/install-python/)

```sh
MCCAD_MAC_SIGN_ID='Developer ID Application: …' /bin/bash desktop/build-mac.sh "/absolute/path/Outpace.app"
codesign --verify --deep --strict "/absolute/path/Outpace.app"
"/absolute/path/Outpace.app/Contents/MacOS/McCAD" --engine-check
"/absolute/path/Outpace.app/Contents/MacOS/McCAD" --viewer-check
uv run --locked python desktop/smoke.py "/absolute/path/Outpace.app" /absolute/path/smoke-workspace
```

[Mac releases](https://github.com/lrspeiser/outpace/releases) · [0.19.0 pilot evidence](mac-0.19.md). This build targets macOS 14. Open a saved `.mccad` archive from Finder or use **Open CAD** inside Outpace. Use the [Mac pilot qualification](mac-qualification.md) to notarize the signed build, verify the ZIP, and repeat the offline, project recovery and MCP checks. Multi-Mac and accessibility acceptance are open.


## Review native motion

Ask CAD Chat to plan a clearance study on the accepted native assembly. Give the mate travel in degrees or millimetres, the times and the required clearance. A connected MCP client can also call `motion_case_plan` and `motion_run`. Select the resulting Motion bundle and scrub the solved poses. Use **Show clearance violation** or **Show tightest sample** to jump to the relevant pose and highlight the two parts. **Sample STEP** and **End STEP** reveal the checked files in Finder. [Native motion examples and proof scope](native-motion.md)

## Review shop drawings

Ask CAD Chat for assembly or part drawings of the accepted native revision. Provide any thickness or other overall requirements you want checked and the coordinate of a section if needed. Select the resulting **Drawing review** bundle and click **Open drawing** to view the checked PDF. The Checks inspector shows the model spans alongside their targets, and **Show STEP** reveals the source CAD. [Drawing workflow and sample files](shop-drawings.md)

## Review cable routes

Ask CAD Chat or a connected agent to run the harness check from the pinned board-fit review. Give it the remote endpoint and pin map, wire and plug information, and the proposed waypoints. In **Harness**, switch candidate routes and click an issue to highlight the affected solid. The selected passing route provides its STEP and cut list. [Harness workflow and DC export](harness-routing.md)

## Review a KiCad board and its enclosure

Open a `.kicad_pcb` through **Open CAD**, or use a connected agent to import and position a signed board revision on an enclosure. Select **Electronics** to open the board files and highlight body, access or mounting issues. [KiCad and enclosure workflow](eda-fit.md)

## Review a shop packet

Ask CAD Chat to gather the signed CAD, drawing and BOM for the accepted revision. Use **Delivery** to open the PDF and inspection worksheet, and click a failed check to highlight the affected occurrence. A released packet displays its reviewer and offers **Show release ZIP**. [Reviewer configuration and approval workflow](shop-release.md)

## Review materials and mass

Ask CAD Chat to compare materials on the attached revision and give it a mass budget. Material options open with the **Mass** inspector, showing weight, center of gravity, stock references and issues. Select a row to highlight the occurrence. Apply the option to lock the selected material data into the native project. [Materials and mass workflow](materials-and-mass.md)

## Review a structural case

Ask CAD Chat to analyze one part of the attached revision. Supply the material properties, supported faces, load faces and any displacement or stress limit. For an imported STEP assembly, plan the case against its checked export handle through MCP. Open the resulting **Structural review**, choose a load in **Analysis** and select **Displacement** or **Von Mises** to see the calculated surface field. The inspector shows the two-mesh comparison and the displayed deformation scale. **CAD** returns to the original model. [Structural analysis and benchmark](structural-analysis.md)

## Review a bolted joint

Ask CAD Chat for a joint check on the attached revision and supply the plate, bolt and nut occurrences, loads and sourced allowables. Select the resulting **Fastener review** bundle, then choose a load and scenario in **Fasteners**. Click a result row to highlight the bolt and the affected member or nut. [Joint check workflow and sample](bolted-joints.md)

## Review a bill of materials

Ask CAD Chat to prepare the bill from the accepted revision with a batch size and known inventory. In **Buy list**, inspect the pieces needed, available stock and order packs. Click a part or a purchase line to highlight its occurrences. **Show BOM CSV** and **Show order CSV** reveal the signed worksheets. [Catalog and purchasing workflow](vendor-bom.md)
