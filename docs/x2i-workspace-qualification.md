# Outpace workspace and WCP X2i qualification

The qualification uses WCP's inverted X2i, tube-mount kit KIT-0094, with two Kraken X60 motors per corner. The 27 × 27 in frame was a demo assumption. The fitted configuration includes a removable belly pan and nominal equipment and bumper geometry. The full swerve module comes from WCP's WCP-1702 STEP. Outpace generated the rails, gussets, pan, fastener envelopes, and supporting structure.

- [WCP X2i product and configurable kit](https://wcproducts.com/products/swerve-x2i)
- [WCP kit contents](https://docs.wcproducts.com/welcome/gearboxes/wcp-swerve-x2/general-info/kit-contents/complete-kits)
- [WCP-1702 tube-mount drawing](https://wcproducts.info/files/frc/drawings/Web-WCP-1702%20-%20Swerve%20X2i%20%28Tube%20Mount%29.pdf)

## What Outpace did

1. It generated a rail and mounting-hole wireframe. The agent then opened one footprint question while CAD was available to inspect. The filmed run used a 27 × 27 in square.
2. It fitted four copies of the pinned WCP module in the real assembly. The first pan collided with two fixed motor bodies per corner. The Boolean overlap per motor was approximately 6,992 mm³. That initial candidate stayed a preview.
3. It generated two local motor relief pockets per corner while preserving the rail holes. The revised detailed STEP reopened with 584 valid solids, 40 intended threaded overlaps, zero unexpected overlaps, and a nominal swept clearance bound of 11.94 mm for the modeled rotating geometry against the modeled frame.
4. It produced the assembly and per-part STEP exports, the shop PDF, checked DXFs and drilling schedules. The shop plan has no lathe work. WCP motor models are catalog geometry. Their outer solids were repaired by removing disjoint internal shells, and their exterior bounds were checked.
5. Parts & cost refreshed exact public WCP SKU prices. Its subtotal covers items with verified prices, in USD, before tax, shipping, or fabrication. Lines without a price remain open. The storefront observations can change.

Physical test, fastening torque and retention, harness routing, tire deformation under load, camera or bumper integration, and current competition compliance remain engineering review items.

## Low-profile follow-up

An existing project opened at its accepted revision, while the local conversation had no base revision. The brief was saved, but the agent repeated the same stale-base error four times. The upright assembly stayed on screen. The revised chat resolves missing context before starting the tools, checks a viewed result against the ledger, and reports the actual CAD outcome.

A replay on a project copy used ChatGPT via Codex to read the revision, update the brief, set checks, make a 48-solid wireframe, build a detailed option and ask one question about the intended surfaces. The accepted revision did not change. The following measurements come from reopening both drivetrain STEP files.

| Dimension | Accepted | Low-profile preview |
| --- | ---: | ---: |
| Battery envelope height | 170 mm | 80 mm |
| Radio deck posts | 152.4 mm | 38.1 mm |
| Breaker deck posts | 76.2 mm | 38.1 mm |
| Lowest X60 housing below pan | 46.04 mm | 46.04 mm |
| Lowest X60 housing above nominal tire plane | 52.38 mm | 52.38 mm |

The wider battery footprint required relocating the stops, straps, supports and pan holes. The first attempt passed the 196-solid generated assembly check. Adding WCP geometry revealed four brace-to-motor collisions, about 2,537 mm³ each. For the video we recovered the rejected fit files manually and replayed them as a separate checkpoint. The corrected design moves the brace centerlines from ±127 to ±44 mm and returns the straps under the braces. The assembly reopened with 584 valid solids, 40 intended threaded interfaces and zero unexpected module intersections. All 13 DXFs reopened. The 11.94 mm steering sweep bound is independent of the floor measurement.

The floor datum uses the four modeled tire bottoms. The report measures the eight pinned X60 exterior solids. In **Checks**, choose **Highlight motor housings** to locate them. Loaded tire compression, ramps, impact, cables and chassis flex can change real clearance. The straps are in contact with the brace undersides. Check abrasion, strap tension, fasteners, terminal access and the actual battery's permitted orientation before fabrication. The modeled equipment envelopes do not establish fit for a particular battery or prove the minimum achievable height. The preview remains open for review.

To request the layout via `design_synthesize` or `POST /v2/synthesize`, use the following requirement inside the request. Supply the current `base` for an existing project. The pinned WCP-1702 file must be available on the server.

```json
{
  "project": "x2i-low-preview",
  "requirement": {
    "kind": "swerve_base.v1",
    "module": "x2i",
    "outfit": true,
    "low_profile": true,
    "width_in": 27,
    "depth_in": 27,
    "max_mass_g": 32000,
    "include_vendor_step": true
  }
}
```

The default layout stays upright. The detailed fitted X2i report exposes `ground` in `vendor-fit.json` and in the bundle's `swerve.vendor` data. The frame-only and wireframe paths have no measured X60 floor clearance.

### Improvements identified during the follow-up

1. Keep the most recent failed exact fit beside the corrected option. Let the user jump to the conflict directly from chat without a manual replay.
2. Show a change summary for each request with the previous value, preview value and unchanged constraints. Include a side view with dimension lines from the wheel plane to the motor and pan.
3. Connect typed brief checks to the measurements in the signed fit and drawing reports. Separate measured dimensions, simulated limits and unresolved physical approvals. The current free-text checks can still say unverified for dimensions available elsewhere.
4. During the longer vendor check, show the fitted frame as an intermediate checkpoint so the user can inspect the new equipment before the detailed import completes.

## What needed a workaround

| Priority | Workaround during this run | Build next |
| --- | --- | --- |
| 1 | The user used “reverse,” and the catalog identifies the WCP product as X2i inverted. The demo scoped this interpretation explicitly. | Build a versioned vendor configuration picker with aliases and compatible selections for base kit, mount, ratio, motor and encoder. Attach the exact selected SKU and STEP fingerprint to the native feature. |
| 1 | The tool-run qualification had a dedicated swerve family. The first collision was reproduced and published as a signed result for replay after the synthesis search discarded its temporary directory. | Retain failed exact trials as inspectable, paged checkpoints in all synthesis flows. Expose input, affected occurrences, reason for rejection, and proposed correction to chat, viewer, MCP and HTTP. |
| 1 | The pan relief had to be added as a family-specific geometric edit. | Add a general keep-out operation that derives machinable clearances from a selected vendor body or a motion envelope. Recheck fastener holes, minimum ligament, tool access, structure and adjacent parts after each change. |
| 1 | The full module validation used a preinstalled, pinned WCP STEP. | Discover and approve a pinned catalog asset from the app or MCP, validate units, grouping, topology and stable identities, and cache it safely for other users. |
| 1 | Public exact-SKU WCP prices refreshed live. Other supplier lines required a retained offer or procurement review. | Add authorized adapters for additional vendors, SKU and pack verification, price breaks, inventory, shipping and dated quote provenance. Compare purchasing deltas across CAD revisions. |
| 1 | The native Parts & cost panel reads assembly rows and vendor takeoffs, and the installed BOM export tools generate their current worksheets. The demo exported its live snapshot via the API. | Export the exact currently displayed estimate as a signed BOM/order snapshot and attach it to the released packet. Add a detached cost basis for labor, consumables and shop quotes. |
| 2 | The demo used external-agent project activity and the native viewer, with explicit camera and recording orchestration. | Record native checkpoints, selection, camera state and engine events as a replayable session. Add milestone video export to Files and expose it through MCP and HTTP. |
| 2 | The first decision was an explicit owner-visible question and the demo used a stated assumption to advance. | Add a visible decision ledger with answered, deferred, superseded, and acceptance-blocking states, tied to requirement IDs. Preserve decisions across project branching and explicit alternatives. |
| 2 | Rigid collision and bounded steering sweep were computed from the vendor model. The fitted device layout has nominal parts. | Verify harness service paths, tool access at torque, wheel sweep including loaded tread, fastener load paths, tolerance stacks, and packaging loads in a shared qualification plan. |
| 2 | The native part picker can select visible occurrences, and accepted-native CAD can resolve selectable edges. Imported subassembly topology has more limited contextual editing. | Unify face, edge, hole, feature and occurrence IDs across native and imported CAD. Preserve picks across rebuilds and connect purchase rows to the relevant parts and mating interfaces. |
| 3 | The standalone test app was built and signed locally using the installed runtime. | Run multi-Mac QA, package and notarize the release, and update the signed distribution feed after approval. |

## Shared workspace operations

| Operation | MCP | HTTP POST |
| --- | --- | --- |
| Publish first CAD or a fit checkpoint | `design_iteration_preview` | `/v2/design/checkpoints/preview` |
| Create or answer the current decision | `workflow_decision` | `/v2/workflow/decision` |
| Show an agent update with a signed result | `workflow_activity_append` | `/v2/workflow/activity` |
| Read the brief, decision and project activity | `workflow_read` | `/v2/workflow/read` |
| Read and refresh prices for a signed CAD result | `project_parts` | `/v2/parts/estimate` |
| Build a configured swerve base | `design_synthesize` | `/v2/synthesize` |
| Focus a project section on the Mac | `workflow_focus` | `/v2/workflow/focus` |
| Open signed CAD in the viewer | `viewer_open` | `/v2/viewer/open` |
| Retrieve a STEP, drawing or other signed output | `artifact_read` | `/v2/artifact` |

Use `module: "x2i"`, `include_vendor_step: true`, and `outfit: true` in a `swerve_base.v1` requirement for this configuration. A local installation can provision the vendor STEP with `python -m mccad.wcp --module x2i`.

## Reviewing subsequent changes

The [development review workflow](engineering-review.md) retains completed rejected trials automatically. In a regression test, we deliberately moved the brace centerlines back to ±127 mm on the newer design. This produced four vendor-module collisions and eight additional internal conflicts. The resulting 584-solid model remained available for inspection without changing the accepted revision. The original low-profile design and the deliberate failure are different trials.

The corrected fitted model has 34 planned links and 13 proposed CAN addresses. The [electrical example](engineering-review.md#plan-wiring-and-estimate-voltage-drop) shows how to review the plan and test assumed loads. The plan does not verify connector positions, cable bend radii or the loaded system.

A later four-screw drop-out tray preview contained 207 solids. The comparison used the preceding low-profile layout. The tray preview lacked the full vendor fit, wiring anchors and structural reports. All three checks reopened. A lighter representation of the assembly cannot inherit the 584-solid fit result. Refit the vendor geometry and regenerate evidence on the new assembly before using those numbers.
