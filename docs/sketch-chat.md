# Drawing and 3D CAD

[Watch the Mac workflow](../examples/milestones/94-linked-dimensions.mp4) · [Input](../examples/sketch-chat/constrained.json) · [Initial solid](../examples/sketch-chat/constraint-start.step) · [Resized stock](../examples/sketch-chat/constraint-resized.step) · [Larger hole](../examples/sketch-chat/constraint-finish.step)

## Try it on a Mac

Use **Outpace → Check for Updates…** for 0.19.30 or later. Choose **Files → New**. Select **Drawing** in the header. Your project and conversation stay visible. Swap to **3D CAD** to orbit the part and return to **Drawing** to edit it again.

1. In Top, draw a box and an oval inside it. The other views show dashed projections of the same marks. A dot is an end-on view. Use **Move** on a dashed projection to set the hidden coordinate or on one projected line endpoint to set a slope. Use **Snap** for the grid.
2. Choose **Dimensions**, then enter width 80, depth 45, height 8 and diameter 6, all in millimeters. **Build solid** uses the native CAD engine without a chat model.
3. Once the views refresh, change W to 120 in Top or Front, then H to 15 in Side or Front. Press Return or click **Update CAD**. Fields share values as you type. The views and model refresh after the checked rebuild. Choose **Apply this option** in the chat panel to save the revision.
4. Select **board hole 1** from the feature menu, set Ø to 14 and press Return. Inspect the larger opening and apply the change. Switch to **3D CAD** and back. The selected feature's dimensions come from the CAD source and remain editable after saving.

The video uses scripted input and captures the actual app with shorter waits. Both saved solids measured 120 × 45 × 15 mm. The hole stayed at (60, 22.5) mm while its diameter changed from 6 to 14 mm. The final rotation uses the reimported STEP files. The material density for a newly constrained solid defaults to 1 g/cm³. Choose the real material before relying on mass.

### How constrained outlines work

The first closed outline in each used panel defines a silhouette. Use a box, oval, closed pen stroke, or successive lines joined end to end. Close a line chain within 15 drawing pixels. The local build fits the silhouettes to the entered overall dimensions, extrudes them along the hidden axes and intersects them. Use the extra ovals **after** the outer contour in Top for circular through-holes. A single opening can be given an explicit diameter. With multiple openings, check their estimated sizes and choose each hole separately to edit its diameter. Centers within 1.2% of the stock midpoint on an axis snap to its center. Centered bores follow the stock on resize. Off-center coordinates stay fixed in millimeters.

This method approximates freehand curves with straight segments. It does not infer hidden cavities or a fully dimensioned sketch from independent open strokes. The hidden depth of a projected line helps communicate a concept to chat. The constrained build uses closed silhouettes and entered sizes. Text and arrows stay annotations. Drawn stock dimensions apply to the part envelope. On existing models select a feature to edit its local dimensions. A feature size can differ from an assembly's overall size.

### Rough ideas and existing CAD

For an incomplete drawing use **Text** on a line or empty space, describe your intent and select **Generate with chat**. The drawing, labels, background and relevant project context go to your configured provider. Inspect the preview, answer one question at a time and verify all inferred dimensions before applying. [Earlier sketch interpretation video](../examples/milestones/92-whiteboard.mp4)

**Generate with chat** sends the drawing once. Its message keeps the original sketch. When the preview appears, describe the next change in the same chat. For example, after marking a cutout you can ask “Make that scoop deeper” without attaching the old view again.

To keep referring to one drawing, turn on **Pin** beside **Generate with chat**. You can also select **Open sketch** on a sent message and choose **Pin to this chat**. Select **Unpin** above the composer to stop including the drawing. A pin stays in this chat across restarts and clears when you apply a new CAD revision. An unpinned drawing takes precedence for its own message and leaves an existing pin in place for later messages.

On supported native models the feature menu includes dimensions on rectangular extrusions, cylinders, polygon profiles, named linear sketch constraints and enclosure parameters. If an exposed parameter is unavailable, use the native feature inspector or chat. Use **Mark up view** for the current oblique camera. Turn off **Show model** for a clean whiteboard. Keep the current project open until you save or send your work. Switching files discards unsent strokes.

[Watch MCP switch views and retrieve a STEP annotation](../examples/milestones/95-step-and-mcp.mp4). The video uses a reopened native design and a separate import of the final STEP. Both show a 120 × 45 × 15 mm part. The last frame is the annotated PNG returned by `drawing_step`.

Open a STEP assembly and finish any pending placement. **Drawing** projects the current placed meshes into three views. The overall spans are reference dimensions from the placed bounding boxes. Use **Save markup** to store the marks for that placement revision. This leaves the STEP geometry alone. A STEP file does not supply the originating CAD feature history. Use the placement editor to move imported components. On standalone results, annotations are temporary.

Sketch references are local to a project, branch and base revision. Select a thumbnail to review a past drawing. The active reference stays attached to follow-ups until you detach it, replace it, apply a revision or move to another base. Detaching stops future sends of the image and preserves its original chat entry. A new sketch supersedes the old reference.

A screen arrow identifies a region visually. It does not establish a precise face selection or a 3D measurement. Use a clear view, select the feature when possible, and give critical dimensions. Confirm scale, hidden geometry, material and fit before manufacturing. A projected silhouette check alone cannot establish them.

## Drive the same workflow from MCP

Use the local server configured by **Connect agent**. The following example uses the workspace tool names with their inner request objects. Wrap each object as `{"request": …}` for MCP. Send the inner object alone as JSON for the authenticated local HTTP API. Team credentials do not grant this local model access.

| MCP tool | HTTP POST | Result |
|---|---|---|
| `drawing_inspect` | `/v2/drawing/inspect` | Read driving values and the axes shared between views. With `viewed_run` and `include_png`, also project that STEP. |
| `drawing_preview` | `/v2/drawing/preview` | Build or resize the pinned native model. Returns a reviewable preview. Set `include_png` for updated views. |
| `drawing_step` | `/v2/drawing/step` | Read an imported STEP board or save a replacement set of annotations on a placement revision. |
| `sketch_submit` | `/v2/sketch/submit` | Stores vector strokes and a flattened reference locally. Returns a signed `sketch` handle. |
| `sketch_read` | `/v2/sketch/read` | Returns the stored strokes. Set `include_png` to true for the composite PNG in `png` as base64. |
| `sketch_chat` | `/v2/sketch/chat` | Uses local ChatGPT via Codex. Returns previews, any checkpoints, one pending `question` or null, and a signed `continuation`. It never commits. |

### Build and edit locally

[Run the MCP example](../examples/linked_dimensions.py) in a fresh workspace. Use a development checkout with the native compiler built or supply the Mac executable.

```sh
uv run --locked --extra tracking --extra vision python -m examples.linked_dimensions /tmp/outpace-drawing --app /Applications/Outpace.app/Contents/MacOS/McCAD
```

Omit `--app` for the development server. The tracking extra supplies OpenCV for pen simplification and projection. The example writes three STEP files and three PNGs with a shared scale within each set of views. It leaves all results as previews.

Send [the board JSON](../examples/sketch-chat/constrained.json) to `sketch_submit`. Then call `drawing_preview` with the returned sketch handle.

```json
{"project":"drawing-constraints","include_png":true,"edit":{"sketch":"<signed sketch>","values":{"width":80,"depth":45,"height":8,"diameter":6}}}
```

Call `drawing_inspect` with that project and `viewed_run` set to the returned run ID. Read `features` and choose a driving value. For a saved design pass its current revision as `base` and supply its branch. To build on a preview keep its parent base and add the preview's `viewed_run`. Use millimeters on a 0.001 mm grid.

```json
{"project":"drawing-constraints","viewed_run":"<run>","edit":{"feature":"board_stock","values":{"width":120,"height":15}}}
```

Use `change_commit` only after inspection and approval with the project, returned revision and signed preview handle. Scoped agent sessions also expose `drawing_inspect` and `drawing_preview` with the session's pinned context. In desktop MCP, `viewer_set_view` accepts `{"run":"<displayed run>","canvas":"drawing"}` or `"cad"`. Check the receipt and current viewport with `viewer_context`.

For imported STEP use `drawing_step` with `thread` and the numeric placement `revision`. Omit `strokes` to read, or supply the complete list of marks to replace them. An empty list clears saved marks. `reference_mm` gives width, depth and height. `background_png` contains the three unmarked 720-pixel views in Front, Side, Top order. `annotated_png` includes any markup. Use `include_png:false` for metadata alone.

### Submit a whiteboard

Send the [earlier chat walkthrough input](../examples/sketch-chat/whiteboard.json) to `sketch_submit`. Set `view` on every mark to `front`, `side` or `top`. Width and height describe **one square** of 64–1024 pixels (720 in the Mac app). Supply only the original strokes. Read back `projections` with `sketch_read`. Each entry corresponds to one stroke in order and gives the linked endpoints for the other views. The image returned by `include_png` also includes headers, labels and construction lines.

* Points are pixels from the upper left. Positive X points right in Front and Top. Positive Y points right in Side and up in Top. Positive Z points up in Front and Side.
* Optional `depth` locates the stroke on its missing positive axis, Y for Front, X for Side, Z for Top. It ranges from 0 to panel width minus 1. Omit it to leave the position unknown. A line may also include `end_depth` for a different coordinate at the second endpoint.
* Use a polyline for `pen`, two points for `line`, `box`, `oval` or `arrow`, and one point plus a `label` for `text`. Attach a `label` of up to 240 characters to any stroke. Optional `label_at` positions the caption on its source panel. Allowed colors are blue, red and green. Use up to 128 strokes, 16,384 points and 6,000 label characters per request.
* On an existing project include the current `base`. For markup, send `viewed_run` plus `background_png`, a base64 PNG with Front, Side and Top side by side, without headers. The engine checks project, revision and pixel dimensions. The client supplies the correct camera images for that run.
* Flat drawings still work. Omit all views and depths and use one 64–2048 pixel canvas per axis. For flat markup use one background of the declared size. See the [flat contour input](../examples/sketch-chat/drawing.json).

For the linked example, use `project` equal to `three-view-plate` for the entire conversation and supply `text` such as “Build from the labels on my board.” The next request shows the flat contour example.

**Request a draft** with `sketch_chat`. Keep the returned sketch handle unchanged.

```json
{
  "project": "sketch-from-ink",
  "sketch": "<sketch_submit result.sketch>",
  "text": "Trace this face at 100 mm wide. Draft a solid first and ask me about thickness."
}
```

**Answer the question** with another `sketch_chat` call. Echo the exact `question.prompt`. Include `option` when there is more than one preview. For a new instruction that does not answer the question, omit `answer_question`. Use the same branch and base throughout the conversation.

```json
{
  "project": "sketch-from-ink",
  "sketch": "<same sketch handle>",
  "continuation": "<previous result.continuation>",
  "option": "<selected result.options[i].id>",
  "answer_question": "<previous result.question.prompt>",
  "text": "Use 9 mm."
}
```

Inspect the option's `brief_checks`, `issues`, `ready` and, when traced, `image_check`. Use its signed `handle` with `desktop_present` or `artifact_manifest` and `artifact_read`. Resolve pending questions and obtain approval before using `change_commit` with `project`, `revision` and `preview` (the signed option handle). A changed base requires a fresh drawing.

### Bring your own agent

To run without a second language model call, use `sketch_submit` and `sketch_read`, then pass `sketch` to `agent_session_start` with the project, branch, brief and current base. The agent can inspect the PNG and use `agent_session_tool` to set independent checks with `set_brief_checks`. Call `sketch_preview` with `width_mm`, `thickness_mm` and `label` for a planar traced part in a new design. This uses the original contours and checks the STEP projection. For a linked drawing use a closed Top outline, optionally followed by Front and Side outlines at the same scale. Each outline should be a box, oval or single closed pen stroke. Include perimeter before openings in each view. When Front supplies the height, omit `thickness_mm`. The engine intersects the silhouettes and checks the STEP projections. Hidden cavities and other details may be ambiguous. For open lines, rough sketches, markup and explicit dimension changes use the native feature tools with `change_preview`.

Call `clarify_design` with one question after a draft exists. Record the reply with `workflow_decision` using `expected_prompt` and `answer`. Start the next session with the same sketch, updated brief and the prior option handle as `viewed`. Use `agent_session_handoff` to offer options to a new Mac conversation. The [integration test](../tests/test_sketch_chat.py) exercises this path without a signed-in model.

## Rebuild the three-view bench stop without chat

[Watch the input and reopened solid](../examples/milestones/93-three-view-step.mp4) · [Board JSON](../examples/sketch-chat/bench-stop.json) · [STEP file](../examples/sketch-chat/bench-stop.step) · [MCP replay](../examples/whiteboard.py)

The stepped front and sloped side each supply geometry that the top view alone cannot show. The top supplies the through opening. Only the width is specified in millimeters. From a checkout with the development dependencies installed, run the example with the packaged engine in a fresh workspace.

```sh
uv run --locked python -m examples.whiteboard /tmp/outpace-bench-stop --app /Applications/Outpace.app/Contents/MacOS/McCAD
```

Omit `--app` to use the Python MCP server in a configured development checkout. The command saves the drawing, STEP preview and a projection report. It does not call a chat provider or commit a revision. In build 50, the recovered solid measured 100 × 50 × 40 mm. The projected area overlap (intersection over union) was 98.47% for Front, 98.76% for Side and 99.16% for Top. The check found one opening in Top. This measures the silhouettes for this example. Inspect the bore and internal geometry before using a traced part.

## Earlier interpretation tests

The Mac sequence uses [scripted input and window captures](../desktop/verify-sketch.swift) with live ChatGPT and a private project. Waiting time is compressed. The side-by-side rotation renders the exported STEP solids outside the Mac viewer. Both reimports measured 80 × 45 × 8 mm. Their through-holes were centered at (40, 22.5) mm and measured 6 mm and 16 mm.

In the [earlier single-view video](../examples/milestones/91-sketch-chat.mp4), the [traced spacer](../examples/sketch-chat/traced.step) uses the local MCP server. The prompt supplied a width, without specifying the outline or naming the openings. The draft was 3 mm thick and the answer changed it to 9 mm. The final top projection had 99.73% intersection over union with the input mask and matched both openings. That number measures this example's two-dimensional agreement only. Model interpretations and provisional dimensions can vary.

## Search a reference document

Use the chat paperclip → **Attach reference…**. PDFs may be up to 64 MiB, 600 pages and 4 million extracted characters. For a large document, register evidence chunks with `artifact_register` and attach the finished file once with `workflow_attach_registered`. Resume at `next_offset` after interruption. For a split PDF set `first_page` to its original starting page. A query batch of up to 16 terms returns up to two matching pages per term. Keep search findings separate from CAD measurements and physical evidence. The file and page index stay in the project workspace. Chat can share the document excerpt and retrieved content with the model. Pages with no embedded text are rendered and checked for blank pixels before OCR. The Mac app uses Apple Vision with English recognition. The headless server uses local Poppler (`pdftoppm`) and Tesseract. Install both tools on its PATH for scanned PDFs. Reattach a document indexed by older releases to upgrade its index. Text on pages that also have scanned figures may be incomplete. Verify recognized numbers, signs and units directly against the page.

Search responses include `ocr_pages`, `blank_pages`, `unreadable_pages` and `unavailable_pages`. A hit or individual page also identifies its `source`. Fully empty or unrecognizable documents produce an error instead of an empty reference.

Call `workflow_attach` then obtain the PDF attachment ID from `workflow_read`. Pass the same project, branch and ID to `workflow_pdf_search` (HTTP POST `/v2/workflow/pdf/search`) with either `query` or a one-based `page` number. Follow `next_offset` with `offset` for more matches or remaining page text. Each result reports `pages` and `no_text_pages`. A scoped agent can use `search_project_pdf` with the ID and search arguments in its current session. Use the physical PDF page index, which can differ from a printed page number.
