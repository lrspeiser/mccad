# Sketch & Chat

[Watch the three-view board](../examples/milestones/92-whiteboard.mp4) · [First STEP](../examples/sketch-chat/whiteboard-before.step) · [Revised STEP](../examples/sketch-chat/whiteboard-after.step) · [Try the input](../examples/sketch-chat/whiteboard.json)

## Try it on a Mac

Use Outpace 0.19.29 or later. Choose **Outpace → Check for Updates…**. Studio Preview users can [install the production app](../README.md) once to receive updates.

1. Choose **Files → New**, then **Sketch & Chat**. Start with whichever view is easiest. Front shows width and height, Side shows depth and height, and Top shows width and depth. Expand a panel with the diagonal arrows. Turn on **Snap** for the grid.
2. Draw a line in Front. Solid ink is your drawing. Dashed lines show its projections. A dot is the end of a line viewed straight on. A first stroke leaves one coordinate unknown, so its projection starts in the middle. With **Move**, drag the middle of the dashed line in Top to set depth. Drag just one projected endpoint for a slope. Moving the original moves the stroke in its own plane.
3. Choose **Text**, click a line, and type “80 mm wide” in the label field below the views. Click empty space with **Text** to place a free note. Use **Move** to reposition labels. Arrows and notes stay in the view where you place them.
4. Draw a box in Top and an oval inside it. Label the oval “Ø6 mm through, centered”. Give a depth of 45 mm and add “Aluminum plate. Ask about thickness.” You can leave the general note empty. Click **Generate CAD**. Outpace sends the board, labels, optional message and relevant project context to your configured model. The default uses ChatGPT through Codex. The CAD engine runs locally.
5. Inspect the draft. Answer one question at a time or keep chatting. For this example type “8 mm” and choose **Send answer**. If several drafts appear, select one in **Options**. Review the assumptions, geometry and checks. **Apply this option** saves the selected revision and exports STEP and GLB.
6. Reopen **Sketch & Chat**. Draw an arrow to the hole in Top, label it “Enlarge to Ø16 mm” and ask to keep the other dimensions. Turn off **Show model** for a clean board in the same project. For an oblique view, rotate the model first, open Sketch & Chat and select **Mark up view** before drawing.

The projections belong to each stroke. Independent marks do not automatically become connected edges. Labels describe your intent and can include measurements, materials and exceptions. Check the resulting dimensions because drawing labels are not locked CAD constraints.

Sketch references are local to a project, branch and base revision. Select a thumbnail to review a past drawing. The active reference stays attached to follow-ups until you detach it, replace it, apply a revision or move to another base. Detaching stops future sends of the image and preserves its original chat entry. A new sketch supersedes the old reference.

Markup works on editable Outpace designs and their native previews. Imported STEP files still use the placement editor. A screen arrow identifies a region visually. It does not establish a precise face selection or a 3D measurement. Use a clear view, select the feature when possible, and give critical dimensions. Confirm scale, hidden geometry, material and fit before manufacturing. A projected silhouette check alone cannot establish them.

## Drive the same workflow from MCP

Use the local server configured by **Connect agent**. The following example uses the workspace tool names with their inner request objects. Wrap each object as `{"request": …}` for MCP. Send the inner object alone as JSON for the authenticated local HTTP API. Team credentials do not grant this local model access.

| MCP tool | HTTP POST | Result |
|---|---|---|
| `sketch_submit` | `/v2/sketch/submit` | Stores vector strokes and a flattened reference locally. Returns a signed `sketch` handle. |
| `sketch_read` | `/v2/sketch/read` | Returns the stored strokes. Set `include_png` to true for the composite PNG in `png` as base64. |
| `sketch_chat` | `/v2/sketch/chat` | Uses local ChatGPT via Codex. Returns previews, any checkpoints, one pending `question` or null, and a signed `continuation`. It never commits. |

### Submit a whiteboard

Send the [walkthrough input](../examples/sketch-chat/whiteboard.json) to `sketch_submit`. Set `view` on every mark to `front`, `side` or `top`. Width and height describe **one square** of 64–1024 pixels (720 in the Mac app). Supply only the original strokes. Read back `projections` with `sketch_read`. Each entry corresponds to one stroke in order and gives the linked endpoints for the other views. The image returned by `include_png` also includes headers, labels and construction lines.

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

## What the video demonstrates

The Mac sequence uses [scripted input and window captures](../desktop/verify-sketch.swift) with live ChatGPT and a private project. Waiting time is compressed. The side-by-side rotation renders the exported STEP solids outside the Mac viewer. Both reimports measured 80 × 45 × 8 mm. Their through-holes were centered at (40, 22.5) mm and measured 6 mm and 16 mm.

In the [earlier single-view video](../examples/milestones/91-sketch-chat.mp4), the [traced spacer](../examples/sketch-chat/traced.step) uses the local MCP server. The prompt supplied a width, without specifying the outline or naming the openings. The draft was 3 mm thick and the answer changed it to 9 mm. The final top projection had 99.73% intersection over union with the input mask and matched both openings. That number measures this example's two-dimensional agreement only. Model interpretations and provisional dimensions can vary.

## Search a reference document

Use the chat paperclip → **Attach reference…**. PDFs may be up to 8 MiB, 600 pages and 4 million extracted characters. A failed upload needs to be attached again. The file and page index stay in the project workspace. Chat can share the document excerpt and retrieved content with the model. For pages without selectable text, attach a page image or run OCR first.

Call `workflow_attach` then obtain the PDF attachment ID from `workflow_read`. Pass the same project, branch and ID to `workflow_pdf_search` (HTTP POST `/v2/workflow/pdf/search`) with either `query` or a one-based `page` number. Follow `next_offset` with `offset` for more matches or remaining page text. Each result reports `pages` and `no_text_pages`. A scoped agent can use `search_project_pdf` with the ID and search arguments in its current session. Use the physical PDF page index, which can differ from a printed page number.
