# WCP X2 fitted practice base

[Watch the 33-second build](../examples/milestones/11-outfit.mp4) · [Six shop sheets](../examples/outfit/results/shop.pdf) · [All frame files](../examples/outfit/results/wcp-x2-fitted-frame.zip) · [Purchase list](../examples/outfit/results/buy.csv) · [Request](../examples/outfit/drive.json)

A 27 × 27 inch base carries four standard tube-mount WCP X2 modules, a removable belly pan, battery restraints, controls and four bumper segments. Both steering center distances are 20 inches. The exterior measures 850.9 × 850.9 mm across the padding before fabric. The CAD datum is the rear left outside corner of the frame. +X points right, +Y forward and +Z up. The floor is Z = 0.

![Rendered CAD of the fitted drive](../examples/outfit/results/assembled.png)

**Use the Rev B drawings together.** The [earlier bare frame](swerve.md) uses the same square cuts and module hole patterns. It lacks 14 vertical pan holes and eight horizontal bumper holes. If the original rails are already made, verify the datums and add those holes. The new bill replaces the 24 inch wide sheet with wider stock. Avoid ordering both sheets or buying a second set of modules.

## Choose the files

| Task | File |
|---|---|
| Open all four detailed modules and the fitted chassis in CAD | Generate `drivetrain.step` locally with the commands below |
| Review the fitted chassis without the supplier solids | [assembly.step](../examples/outfit/results/assembly.step) |
| Program the belly pan | [part-pan.step](../examples/outfit/results/part-pan.step) and [pan.dxf](../examples/outfit/results/pan.dxf) |
| Cut and drill the rest | [Cut list](../examples/outfit/results/make.csv), [hole and slot schedule](../examples/outfit/results/drill.csv), [1:1 DXFs and individual STEPs](../examples/outfit/results/wcp-x2-fitted-frame.zip) |
| Select hardware and plan the harness | [Buy list](../examples/outfit/results/buy.csv), [wire schedule](../examples/outfit/results/wiring.csv), [CAN IDs](../examples/outfit/results/can.csv) |
| Audit the predictions | [CAD and beam checks](../examples/outfit/results/drawing-check.json), [mass breakdown](../examples/outfit/results/mass-budget.json), `loads.json` and `properties.json` in the archive |

### Generate with an agent

After [installation](revisions.md#install), the first command downloads and verifies the [WCP-1701 supplier model](https://wcproducts.info/files/frc/cad/WCP-1701%20-%20Swerve%20X2%20%28Tube%20Mount%29.STEP) on the server. The second launches a real stdio client, calls `design_synthesize`, checks the start and end of the exported STEP through `artifact_read` and verifies every package digest. Open `out/wcp-x2-fitted/drivetrain.step` or share the local `wcp-x2-fitted.zip` subject to the vendor's terms. The detailed model stays local.

```sh
uv run --locked python -m mccad.wcp
uv run --locked python -m examples.swerve_runs --outfit --detailed
```

For an offline build, skip the download and run `uv run --locked python -m examples.swerve_runs --outfit --dest out/local-frame`. Use the [full brief](../examples/outfit/drive.json) directly with `POST /v2/synthesize` or pass it as `request` in the MCP tool. For example, this minimal call uses the same geometry and limits.

```json
{
  "request": {
    "project": "practice-base",
    "requirement": {
      "kind": "swerve_base.v1",
      "width_in": 27,
      "depth_in": 27,
      "outfit": true,
      "max_mass_g": 32000,
      "include_vendor_step": true
    },
    "max_attempts": 1
  }
}
```

* `outfit` defaults to false for bare-frame compatibility. Specify a fitted mass limit because the original 5 kg limit applies when omitted. `max_mass_g` constrains the modeled solids excluding the four purchased modules. The fitted search accepts eighth-inch dimensions from 26 inches per side with a maximum 110 inch unpadded perimeter. These are study bounds. The release example is 27 inches square.
* Set `include_vendor_step` to false to keep the controls, battery, fabrication files and wiring plan without loading WCP geometry. That path cannot check intersections against the modules.
* `equipment_catalog` exposes `wcp_x2.fitted` source links. In the response, `bundle.swerve` carries `purchase`, `mass_budget`, `load_screen`, `shop` and optional `vendor` evidence. Read signed files using `bundle.handle` and [the artifact tools](revisions.md#http-and-mcp-contracts). `revision_build` regenerates the packet from the typed brief. Arbitrary feature edits detach it from the manufacturing generator.
* `drive.json` inside the output is the kinematics file. The example input of the same name lives under `examples/outfit`. Wheel radius, coupling, inversion, sensor zeros and control gains all need hardware tests.

## What to make

| Item | Quantity | Stock or operation |
|---|---:|---|
| Belly pan | 1 | 673.1 mm square blank, 3.175 mm 6061-T6 sheet. Remove a 158.75 mm square at each corner and add R6.35 reliefs. Drill 42 holes and cut four 34 × 6.4 mm slots. |
| Cross and side rails | 2 each | WCP-0922, 685.8 and 635 mm respectively. Drill both walls from both specified faces. |
| Under-pan braces | 2 | 673.1 mm lengths of WCP-1022 square tubing. Each shares two perimeter bolts and uses two inboard bolts. |
| Battery stops | 4 | Two 76.2 and two 50.8 mm pieces from the brace sticks. Fit protective shims to the measured case. |
| Gussets and raised decks | 4 + 2 | From the same sheet as the pan. Cut four 127 mm L shapes, a 240 × 98 mm bridge and a 134 × 91 mm breaker deck. |
| Bumper backers | 4 | 19.05 mm plywood. Two 723.9 and two 685.8 mm long, each 120.65 mm high. Verify actual plywood thickness. |
| Bumper pads | 4 | 63.5 mm closed-cell PE at 2.2 lb/ft³. Two 850.9 and two 685.8 mm long, each 120.65 mm high. Provide red and blue covers and the team's digits. |

Reserve a 36 × 36 inch sheet. The gussets can occupy one offcut strip and the two decks the other. Leave stock for workholding, saw kerf and edge cleanup. No turned parts are required. All standoffs, nuts and bolts are bought. Supply cutter offsets, workholding, tools and feeds for the shop's machine before running CAM. The DXFs use millimetres and finished contours.

* Cut `CUT_OUTSIDE`, `DRILL_THRU` and `SLOT_THRU` according to their operations. Ignore `REFERENCE_ONLY` boundaries on tube drawings. Use the projected lower left of the finished blank as origin. Keep the left end fixed when rotating the rails about X to the outside face. `BORE_DEPTH_1_50` is a shallow 18.6 mm diameter recess 1.5 mm deep on the outboard plywood face. Confirm the actual hardware first.
* Use the 40 kit screws at the X2 flanges. Pan clamps use ten 2.5 inch and four 3.5 inch #10-32 screws. Stops and brace interiors take twelve 1.5 inch screws. Use 26 locking nuts across these joints. Sixteen half-inch screws enter tapped posts. Verify screw projections and grip, tube crush, edge ligaments, bearing, thread locking and tool access in a physical trial. The WCP [kit contents](https://docs.wcproducts.com/welcome/gearboxes/wcp-swerve-x2/general-info/kit-contents/individual-components) define what comes in the module hardware packs.
* Fit the battery low and center it. Feed the loose ends of two [WCP-0385 straps](https://wcproducts.info/files/frc/drawings/Web-WCP-0385.PDF) through guarded slots. Confirm buckle closure clear of terminals and test restraint in every orientation. Fit a full-scale sample of each device pattern before drilling the complete sheet. Check disassembly with the pan supported and power removed.

## What to source and verify

The purchase list includes four KIT-0093 sets, four KIT-0099 ratios, eight WCP-0940 motors and four WCP-1484 sensors, plus stock, controls, fasteners, two batteries in one pack, restraint, wiring supplies and bumper materials. The December 12, 2026 reference subtotal is **$4,016.68 for 16 priced lines**. The other 29 include stock requiring quotes, generic hardware specifications and kit items. Some links open supplier categories. Verify exact variants before ordering. The [VH-109 v1.5](https://andymark.com/products/vivid-hosting-vh-109-frc-radio-v1-5) showed out of stock. Its listed price is included. No purchase is made.

[FIRST specifies Systemcore for 2027](https://www.firstinspires.org/community-blog/2026-systemcore-pricing-and-availability) with one 4 GB unit per team's kickoff kit. Confirm the delivered controller and [adapter contents](https://www.firstinspires.org/community-blog/2026-systemcore-on-sale-date-update). Outpace uses the hole grid measured in [Limelight's simplified STEP](https://downloads.limelightvision.io/cad/SYSTEMCORE_SIMPLIFIED_STEP.step), rotated to 64 × 128 mm. The [public testing repository](https://github.com/wpilibsuite/SystemcoreTesting) describes development hardware. Verify the production power connection, fuse, CAN interface and signal-light adapter before use.

The [2026 manual](https://firstfrc.blob.core.windows.net/frc2026/Manual/HTML/2026GameManual.htm) supplies the earlier mechanical and wiring reference, particularly R402–R405 and R609–R622. Apply the final event rules independently. The modeled backing and pads span Z = 44.45–165.1 mm, with 19.05 mm nominal margin around the earlier bumper zone. Fit fabric at all corners, check bumper mounting rigidity and measure the covered assembly under load. A team number and final wrap pattern depend on the build.

The plan connects the battery through a keyed disconnect and 120 A main breaker to a [REV Power Distribution Hub](https://www.revrobotics.com/rev-11-1850/). It assigns eight separate 40 A motor circuits, separate controller and [radio](https://frc-radio.vivid-hosting.net/overview/wiring-your-radio) supplies and a proposed protected feed to the four encoders. It also lists Ethernet, signal light and a proposed CAN chain with IDs and empty calibration fields. Cable allowances use rectilinear distance between nominal anchors plus 20% and 170 mm, rounded up to 50 mm. Dry-route wires including installed pigtails, measure and add strain relief before cutting. These files describe connectivity. There is no 3D wire routing or electrical simulation. The [bring-up checklist](../examples/outfit/results/bringup.csv) starts unverified.

## What Outpace verified

1. **Fit correction.** The [first trial](../examples/outfit/results/interference.json) had braces at Y = ±25.4 mm relative to center. Each crossed both straps by 1,032.256 mm³. Shifting them to ±88.9 mm moved four rail holes and the corresponding pan pattern. Replaying both positions against the strap solids gives zero corrected overlap and 28.4 mm minimum separation.
2. **Manufactured geometry.** The frame STEP reopened with 196 valid solids. The generator reimported 13 DXFs, checked sections against the part STEPs, probed through-bores, and aligned 40 module axes and 14 pan axes. `inspection.json` covers first-article measurements of the frame and module stack. It does not contain shop measurements.
3. **[Detailed assembly check](../examples/outfit/results/vendor-fit.json).** The local build reopened 556 valid solids including 360 supplier bodies. Two motors per WCP module use [exterior-preserving shell cleanup](swerve.md#evidence-and-limits). Of 180 tested frame-to-supplier pairs, 40 showed expected nominal screw/tap overlap and none showed unexpected intersection. At the supplied wheel roll, a 16-direction radial bound for rotating parts leaves 11.94 mm to the modeled chassis. This includes every modeled part projecting below the fixed plate and conservatively counts the full screw heads. No wheel deformation, cable motion or internal supplier clearances were validated.
4. **Loads.** The 500 N rail case selects 3.175 mm wall stock, with 0.409 mm sag and 18.30 MPa bending. The separate 300 N in-plane module case screens an intact screw group and each single missing screw. Peak nominal shear is 3.93 MPa and bearing is 4.69 MPa. Two simply supported braces sharing the battery weight at an assumed 3g equivalent each see 86 N, predicting 0.383 mm sag and 9.23 MPa bending. This simplified case assumes transfer through the pan. It does not resolve plate flexure, dynamic loads, impact, fatigue, thread pullout or retention strength.
5. **Mass.** The model estimates 21.19 kg including the battery, exposed bumper hardware and approximate purchased device masses. The pan contributes 3.00 kg. Add four [standard steel-gear X2 modules](https://docs.wcproducts.com/welcome/gearboxes/wcp-swerve-x2/overview-and-features/general-specs) at 3.821 lb each and eight [Kraken X60 motors](https://docs.wcproducts.com/welcome/electronics/kraken-x60/kraken-x60-motor/overview-and-features/physical-specifications) at 1.2 lb each for approximately **32.48 kg before harness, fabric and remaining installation details**. Confirm actual wheel and sensor configuration, shared hardware and all weights. The center of mass and inertia in `properties.json` exclude the four purchased modules.

A physical build, electrical inspection, retention and impact tests, control software and driving tests are still required. The movie illustrates assembly order with CAD meshes. It does not validate insertion trajectories.
