# Edit a sequence of solid features

[Watch the fixture replay](../examples/milestones/22-feature-stack.mp4) · [Download STEP and editable source](../examples/counterbore-fixture.zip) · [Replay script](../examples/feature_stack.py)

The demo starts with two mirrored blanks. A stack extends the stock to 12 mm, cuts a four-hole counterbore pattern and rounds the corners. The agent tries moving the drill before the step that creates its reference face. The compiler rejects that order and identifies both steps. Two reviewed alternatives use deeper seats with either square or beveled corners. The chosen assembly has four 6 mm through holes and four 11 mm × 4 mm counterbores in each part. The exported STEP reopened as two solids separated by 10 mm.

## Model a stack

A `feature_stack` has a base solid and an ordered list of named steps. Each step uses the preceding active solid. The [model schema](../contracts/model.json) describes the inputs and units. The `mirror` feature reflects a completed solid across an offset XY, XZ or YZ plane.

| Operation | First supported profile |
|---|---|
| `fuse`, `cut` | Combine the current solid with another named feature. |
| `drill` | Bore along −Z from the top plane of the base or a named earlier step. Use a blind depth or omit it for a through hole. Add a counterbore and a rectangular pattern up to 32 holes. |
| `fillet`, `chamfer` | Round or bevel the four straight, full-height vertical corners of rectangular stock. |
| `mirror` | Reflect a feature result around a global plane to make a handed part. |

The drill needs one horizontal top face at the selected step and the same top elevation in the current solid. Every hole footprint must fit both faces. The chamfer and fillet selectors require one full-height straight edge at each corner. A missing, moved or ambiguous reference blocks the exact preview and names the failed step. General tracking for arbitrary faces and edges and shell features remain on the roadmap.

## Inspect and change an accepted revision

Use `model_tree` to read feature and step IDs with their dependencies. Pin the returned revision when requesting additional pages. In the Mac app, choose **Inspector → Features** and open the stack. Use **Preview suppress**, **Preview restore** or a reorder arrow. Review the rebuilt solid and apply the passing option. The app uses the same checked preview and approval as MCP.

| Purpose | MCP | HTTP |
|---|---|---|
| Read the tree for a native revision | `model_tree` | `POST /v2/model/tree` |
| Check typed edits and affected IDs | `feature_plan` | `POST /v2/features/plan` |
| Build exact preview and check fits | `change_preview` | `POST /v2/changes/preview` |
| Apply the passing preview | `change_commit` | `POST /v2/changes/commit` |

Use `feature.suppress` with `step` and `suppressed`, `feature.reorder` with all the step IDs in the new order, or `feature.step.replace` with `step` and the replacement operation in `value`. The `id` identifies the owning stack. Suppression preserves the step and its settings. An active step cannot refer to a suppressed or later datum. The compiler reports structural dependencies and the proposed revision. The exact preview verifies the shapes and includes per-step evidence in `properties.json`.

## Reproduce it

```sh
uv run --locked python -m examples.feature_stack out/counterbore-fixture
.tools/film/bin/python -m examples.film.feature_stack \
  out/counterbore-fixture out/counterbore-fixture/replay.mp4
```

Use a new workspace. The replay accepts `--app-executable /path/to/Outpace.app/Contents/MacOS/McCAD` to test the bundled Mac MCP server. See the [film setup](milestones.md#reproduce-the-film) for rendering.
