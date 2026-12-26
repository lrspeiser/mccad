# From drawings to parts and from robots to hybrids

These workflows are in the **0.19.15 development preview**. The public 0.19.7 download predates them. The examples run locally without a language model. The Mac app, the workspace MCP server and the HTTP service use the same geometry and simulation code.

[Photo and pen video](../examples/milestones/67-photo-to-cad.mp4) · [Two-view bracket video](../examples/milestones/69-two-view-bracket.mp4) · [Robot comparison video](../examples/milestones/68-robot-hybrids.mp4) · [STEP, editable projects and simulation records](../examples/vision-and-robots.zip)

The videos render exported STEP geometry and calculated results. The deck insertion illustrates assembly. The slowed turn uses MuJoCo positions. Video duration is independent of processing time.

## Extend this to products and imported robots

The [0.19.16 development preview](reefscape.md) adds a third aligned right reference to paired reconstruction and proposal checks. In Brief select **Three views**. The right view has the front edge on its left. Outpace takes depth from the plan, projects the rebuilt STEP into all three views and blocks a mismatched outline, hole or dimension. Run `python -m examples.three_views out/three` to replay a two-view rejection and three-view correction from PNG attachments.

[Open the bracket and base projects, drawings and before-and-after checks](../examples/three-views.zip). In this regression, adding the side view raised the side projection overlap from 82.4% to 98.5%. A separate two-part build matched 98.0% of its combined front projection. Both examples use rasterized drawings. A camera photo with perspective distortion can be less accurate. Run `python -m examples.component_views out/components` to reproduce the assembly on a fresh workspace.

To assemble two to eight photographed components over MCP or HTTP, use `mode="assembly"` in `image_trace` or `image_to_cad`. Provide the overall reference in the main drawing or attachment, its width and view, and a `components` list. Each component gets a unique name, a separate drawing or brief attachment, explicit `width_mm` and `origin_mm` and one of flat, turned or paired mode. Flat needs thickness. Paired needs a front view and accepts an additional right view. The component origins are translations in the common frame. Orient the inputs first. The assembly check compares the combined projection to the overall reference. It cannot validate a hidden component or establish that touching parts are fastened.

## Make a part from a sketch or a photo

1. Choose **New Design → Brief**. Choose **Draw part**, or **Add picture** or **Paste** and then **Build CAD** on the reference. Use a plain background with room around the object.
2. Drag a closed outer shape with Pen, Box or Ellipse. Draw openings inside it. Each stroke closes on release. To trace a photo, start with automatic foreground detection. Try Ink for a closed line drawing. Clear **Keep holes** only if internal markings should be filled.
3. Choose a build method from the table. Enter overall object width in millimeters. For a flat part, enter the thickness too. Missing dimensions yield a provisional draft at 100 mm width or 5 mm thickness. Supply them before saving. Density affects the mass estimate.
4. Choose **Preview CAD**. In **Checks**, inspect the model and overlay. Green marks agreement, orange marks missing material and blue marks excess material. The comparison uses the reopened STEP. If the outline or dimensions are wrong, return to Brief to revise. A successful preview still needs **Save design**. On an existing project, applying the preview replaces its geometry in a new revision.
5. Continue in chat or export the project. To keep the source images available for follow-up work, retain them in the originating workspace. The portable CAD project carries the editable model. The example ZIP also includes the masks and reports.

| Input | What Outpace constructs | What the user still needs to decide |
|---|---|---|
| Flat extrusion | Named rectangular, round or polygonal stock with separate through cuts. Short polygon outlines use editable sketch constraints. | Thickness, markings versus holes, material and allowable wall thickness. |
| Revolve upright profile | A solid of revolution from the width at each height of an upright side view. | Whether the body is rotationally symmetric and solid inside. |
| Top + front | A common volume of the plan and elevation extrusions with separate XZ and XY openings. Choose Front to draw the second reference or select another image from Brief. | Both views must span the same physical X width, with the same left end. Hidden recesses and internal passages need more evidence. |
| Top + front + right | The top and front intersection is trimmed by the right profile in YZ. Reopened STEP projections must match all three views. | Calibrate the top view and align all three references. Supply more evidence for internal details. |
| Agent proposal | An agent supplies a native multi-part graph. Outpace tests its top, front or right projection, optionally checking a second front reference for a top view. | Missing views, perspective, occlusion and design intent. The comparison cannot establish hidden geometry. |

A single perspective photo of a complex assembly is underdetermined. For such a product, use ChatGPT via Codex with attached views and ask for an editable proposal. For example, ask it to identify separate parts, list assumptions and call `image_to_cad` in proposal mode. The automatic local tools handle bounded silhouettes. The tests below use supplied inputs and deliberate bad proposals, with no remote inference.

### What the checks catch

- The [public-domain wrench photo](../examples/pictures/README.md) is an example flat approximation at an assumed 200 mm width and 6 mm thickness. Reflections are filled. Projected overlap does not measure manufacturing accuracy.
- A 12 mm shift in one plate bore still gave about 97% silhouette overlap. The missing opening check rejected the proposal.
- In the [bracket](../examples/picture_parts.py) test, lowering the horizontal bore 9 mm left the top view unchanged. The front view exposed the error. The corrected model spans 120 × 65 × 42 mm, with two vertical cuts and a transverse bore. The source has nine features, including the two silhouettes and their intersection.
- The default area test requires 90% intersection over union. Each significant opening must match a separate opening with at least 70% shared area relative to the larger of the two. A local distance bound of the simplification tolerance plus two pixels helps catch small missing corners. Each view has its own scale, fixed by the declared width. The program compares the lower-left-aligned silhouettes without stretching either axis. Image resolution and edge simplification limit accuracy. Openings under 12 raster cells can be removed as noise.

## Compare robots

For the worked example, open `hybrid.mccad` from the ZIP, then **Checks → Compare fitted robots**. Select the original **660.4 mm frame with 184.15 mm posts** and **698.5 mm frame with 209.55 mm posts**. Leave the swap option enabled. Enter a maximum width of **850 mm**, minimum load top of **420 mm**, and a **5 m** sprint in **1.4 s**. The remaining fields are illustrative. Each row in Checks opens that assembly. The Files tab exposes candidate STEP files, inputs and trial data.

Outpace examines two to six designs in one common coordinate convention, with +Y forward, +Z up and wheel centers forming a rectangle. The Mac picker recognizes exact native swerve revisions. For general assemblies give the agent explicit dimensions, a ground center, drivetrain and a module mapping. The full workspace tools also accept designs in different projects and checked STEP assemblies. Scoped chat compares native revisions of the attached project and includes the current revision. Use the workspace server for cross-project or exchange inputs.

| Example | Width incl. bumpers | Top of load | Estimated mass | 5 m from rest | Drive conditions passed | Mission outcome |
|---|---:|---:|---:|---:|---:|---|
| Compact, low deck | 825.5 mm | 400.5 mm | 34.76 kg | 1.367 s | 63 / 75 | Too low |
| Wide, raised deck | 863.6 mm | 427.5 mm | 36.05 kg | 1.381 s | 54 / 75 | Too wide |
| Compact, raised deck | 825.5 mm | 427.5 mm | 35.09 kg | 1.370 s | 59 / 75 | Meets nominal gates |
| Wide, low deck | 863.6 mm | 400.5 mm | 35.71 kg | 1.377 s | 54 / 75 | Too wide and too low |

These are Outpace practice designs chosen to demonstrate a tradeoff. The dimensions and sprint target are example requirements. They do not represent official game rules. Each robot has 212 modeled occurrences. The nominal 4 kg payload is included in the CAD. Four assumed 2.2 kg wheel module masses are added for simulation. Separate sprint and yaw tests start at rest and finish **at speed**. Stopping distance is a separate ideal estimate.

The comparison tries every ordered frame and donor pair with a declared module. A swap translates the donor datum onto the receiver without rotation or scaling. It checks interface IDs, named seats, contact paths for every transferred member and positive-volume intersections. The 16-piece raised module fits the small frame in this experiment. Touching does not prove attachment, fastener engagement, stiffness or durability. The example uses the top of a rigid load envelope, with no moving lift simulation.

Only candidates meeting all nominal gates enter the ranking. More passing drive conditions wins, followed by shorter combined sprint and turn times and then lower mass. If all fail, the recommendation is null and the first parent opens for inspection. A compatible native cargo hybrid gets an editable source only when the generator reproduces every part fingerprint and pose. Choose **Edit recommended hybrid in Chat** to stage a new preview. Review before applying. Other swaps retain STEP and GLB for exchange and subsequent edits.

### How to interpret the predictions

- Outpace computes total mass, center of gravity and yaw inertia from the placed geometry, density assignments, overrides and optional corner masses. For STEP, provide a density or every occurrence mass. Each occurrence must represent one valid solid.
- MuJoCo advances a constrained slide and a separate yaw joint at 2 ms steps. SciPy integrates the same force model with an adaptive solver. Arrival times must agree within 6 ms and finish within 15 s. Numerical agreement checks integration, while the drive constants and model remain assumptions.
- The default aggregate drive uses 900 N stall thrust and 600 A stall current at 12 V, a 200 A limit, 5 m/s free speed and 10 A auxiliary demand. The example assumes a 12.6 V pack, 15 mΩ series resistance, 1.05 tire friction and 0.02 rolling coefficient. A linear motor model and a grip cap bound thrust. ngspice replays the sprint current on the series supply circuit. An unavailable executable is reported. Setting `require_spice` blocks a recommendation when replay is missing. A divergent or failed replay blocks it regardless.
- Each viable assembly gets a separate vectorized sweep across five grip factors (0.8–1.2), five resistance factors (0.7–1.3) and three pack voltages (nominal ±0.5 V and nominal). The 300 rows cover four assemblies. The sweep uses the drive equations directly. MuJoCo, SciPy and ngspice run on nominal cases. Pass fractions describe this grid, with no probability distribution or physical validation.
- No wheel steering transients, slip dynamics, controller delays, field contact, battery chemistry, thermal derating, scoring strategy or match outcome are modeled. Mechanical clearance and support limits are screening results. A recommendation is specific to the task and supplied data.

## MCP and HTTP

Call MCP tools with a `request` object. POST the contents of that object directly to HTTP. Use [the generated schemas](openapi.json) for field names and limits. Workspace publishing uses signed result handles. A preview never moves the project head until `change_commit` succeeds.

| Tool | POST route | Use |
|---|---|---|
| `image_trace` | `/v2/picture/trace` | Read `workflow_attach` or `workflow_read` image IDs, or send pixel loops. Inspect the proposed editable source. |
| `image_to_cad` | `/v2/picture/preview` | Add a unique key and the current base revision if one exists. Inspect `image_check`, the masks and the overlays. |
| `robot_inputs` | `/v2/robots/inputs` | Read revision history, suggestions and occurrence names. Review inferred dimensions and corner masses. |
| `robot_compare` | `/v2/robots/compare` | Send a project, robot list and shared mission. Read `comparison.cases`, `ranking`, `recommendation` and failure reasons. |
| `robot_hybrid_preview` | `/v2/robots/hybrid` | Supply the signed comparison handle, passing candidate ID with `source_file`, project, branch, base and key. Rebuild and inspect the editable proposal. |

A minimal drawing uses the top-left pixel as the origin. The first loop is the outside. Subsequent loops are holes.

```json
{
  "project": "edge-plate",
  "key": "plate-1",
  "width_mm": 100,
  "thickness_mm": 6,
  "drawing": {
    "width": 440, "height": 240,
    "loops": [
      [[20,20],[419,20],[419,219],[20,219]],
      [[160,90],[279,90],[279,149],[160,149]]
    ]
  }
}
```

For a native comparison, start with `robot_inputs` and use the desired `suggestion` objects as `robots`. For exchange, import the file, publish a checked assembly with `cad_export` or `assembly_edit`, and use `{"kind":"exchange","handle":"…"}` as the source. The `module` object contains `members`, the receiver `mount`, `seats`, the load `target`, a common `interface` and `datum_mm`. Without a declared group the design only enters as a parent. The comparison caps inputs at 2,400 total occurrences. Use subassemblies for larger designs. The desktop MCP server can select any generated GLB with `desktop_present` and a scene such as `candidate_3`.

## Reproduce the examples

Run these commands from a checkout with Rust, uv and ngspice on PATH. Use fresh output directories. The examples explicitly commit the accepted designs in isolated workspaces. They do not need an LLM, a subscription, vendor STEP downloads or hardware.

```sh
cargo build --locked --release
uv run --locked --extra vision --extra arena python -m examples.picture_parts out/photos
uv run --locked --extra vision --extra arena python -m examples.robot_arena out/arena
uv run --locked --extra vision --extra arena python -m pytest -q tests/test_vision_arena.py
```

The robot replay requires ngspice. For a local Mac build, set `MCCAD_MAC_NGSPICE` to the absolute path of a standalone arm64 executable before running `desktop/build-mac.sh`. Otherwise the comparison looks on PATH. The local preview includes the simulator. Results contain `robot-comparison.json`, sanitized inputs, STEP, GLB, motion CSV, sensitivity CSV, MuJoCo XML, circuit netlists and ngspice output. Signed receipts are workspace-local. A saved hybrid does not turn its prior drive predictions into guarantees for later revisions.
