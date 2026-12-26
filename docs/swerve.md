# Build a WCP X2 drive base

**For the revised chassis use the [fitted base](outfit.md).** The original frame below lacks pan and bumper holes. Its controls list records the older roboRIO configuration. Use the fitted bill for the Systemcore base.

[16-second assembly](../examples/milestones/10-swerve.mp4) · [Four drawing sheets](../examples/swerve/results/shop.pdf) · [Frame CAD and shop package](../examples/swerve/results/wcp-x2-frame.zip) · [Detailed request](../examples/swerve/drive.json)

The example uses four standard bottom-mounted WCP X2 modules on a 27 × 27 in aluminum frame before bumpers. Steering axes are 20 in apart in both directions. Frame coordinates start at the rear left outside corner with +Y forward and +Z up. The assembled wheel contact plane is Z = 0 at nominal tread diameter.

![Completed drive base with the four standard X2 modules](../examples/swerve/results/assembled.png)

## Open the right file

* **Full drive**. Generate `drivetrain.step` with the detailed request below. This includes four copies of WCP’s module geometry with motors, encoders and wheels. The original supplier asset and the full-detail generated STEP stay on the local machine.
* **Frame and mounting screws**. [assembly.step](../examples/swerve/results/assembly.step) is the small 48-body assembly. It opens without a vendor download. Its mass is 3.764 kg including approximate screw volumes. This excludes the modules.
* **Make parts**. Each STEP uses local machining coordinates. All dimensions in DXF and CSV are millimetres, independent of the frame input units. [make.csv](../examples/swerve/results/make.csv) gives quantities and [drill.csv](../examples/swerve/results/drill.csv) the full hole schedule.

| Make | Stock | Quantity | Solid | 1:1 layout |
|---|---|---:|---|---|
| Front and rear tubes | 2 × 1 × 0.125 in, 685.8 mm long | 2 | [Cross STEP](../examples/swerve/results/part-cross.step) | [Cross DXF](../examples/swerve/results/cross.dxf) |
| Left and right tubes | Same section, 635 mm long | 2 | [Side STEP](../examples/swerve/results/part-side.step) | [Side DXF](../examples/swerve/results/side.dxf) |
| Upper corner gussets | 3.175 mm sheet, 127 × 127 mm envelope | 4 | [Gusset STEP](../examples/swerve/results/part-gusset.step) | [Gusset DXF](../examples/swerve/results/gusset.dxf) |

Square the tube ends before setting the drilling datum. Align the 25.4 mm wide surface upward. Use `DRILL_THRU` for the ten 5.30 mm holes per tube through both walls. The tube rectangle is `REFERENCE_ONLY`. Use the same drill layer and `CUT_OUTSIDE` on the gussets. The inner corner has a 12.70 mm radius. No custom lathe operations are required. Select CAM, cutters, fixtures, tabs and machine settings for the actual equipment. Trial-fit one corner before making the rest.

## What to order

[Purchasing CSV with links and SKUs](../examples/swerve/results/buy.csv) · [Additional systems for powered operation](../examples/swerve/results/bringup.csv)

| Quantity | WCP item | Extended USD |
|---:|---|---:|
| 4 | [KIT-0093 standard X2 tube mounts](https://wcproducts.com/products/swerve-x2) | 799.96 |
| 4 | [KIT-0099 X1/X2 8 mm SplineXS gear sets](https://wcproducts.com/products/kit-0099) | 299.96 |
| 8 | [WCP-0940 Kraken X60 with integrated Talon FX](https://wcproducts.com/products/kraken) | 1,743.92 |
| 4 | [WCP-1484 CANcoder](https://wcproducts.com/products/ctre-sensors) | 293.96 |
| 4 | [WCP-0922 plain 47 in tubes](https://wcproducts.com/products/aluminum-tubing) | 107.96 |
| 1 | [WCP-1315 24 × 48 in sheet](https://wcproducts.com/products/aluminum-sheets) | 174.99 |
| | **Reference subtotal** | **3,420.75** |

Prices are the WCP catalog snapshot of December 12, 2026. Recheck SKUs, revisions, availability and pricing. A suitable 12 × 12 in offcut with enough workholding space saves the full sheet cost. Tax, shipping, consumables, labor, electronics deck, controller, IMU, power distribution, harnesses, battery, radio and bumpers are outside the subtotal. No orders are placed.

The [module kit](https://docs.wcproducts.com/welcome/gearboxes/wcp-swerve-x2/general-info/kit-contents/complete-kits) includes hub, tread, fork, bevel gears, motor spacers and WCP-1700 hardware. The [hardware list](https://docs.wcproducts.com/welcome/gearboxes/wcp-swerve-x2/general-info/kit-contents/individual-components) includes a magnet, encoder mount and ten WCP-0261 screws per corner. Confirm those contents before ordering extras. The [ratio kit](https://docs.wcproducts.com/welcome/gearboxes/wcp-swerve-x2/general-info/kit-contents/ratio-kits) supplies the drive and steering pinions. Use the X1 arrangement with 12T drive, 54/38 double gear, 18T spur and 15/45 bevel pair. Drive reduction is (54/12)(18/38)(45/15) = 6.39474. The 10T steering pinion gives [12.1 steering turns per azimuth revolution](https://docs.wcproducts.com/welcome/gearboxes/wcp-swerve-x2/general-info/ratio-options).

## Generate through MCP or HTTP

From the repository root after [installation](revisions.md), run the following commands. The first verifies and installs the published STEP by SHA-256. The second launches Outpace over stdio, calls `design_synthesize`, reads the first and last signed STEP chunks through `artifact_read` and writes the verified files and ZIP under `out/wcp-x2-drive`.

```sh
uv sync --locked
cargo build --locked --release
uv run --locked python -m mccad.wcp
uv run --locked python -m examples.swerve_runs --detailed
```

The installer also accepts an existing file as its only argument. The default cache is `~/.cache/mccad`. Set `MCCAD_WCP_DIR` on both installer and server to override it. The server accepts no asset URL or path from an agent. A changed or absent file causes an explicit error on a detailed build. Provision the server once. Allow several minutes for the detailed conversion and reimport. The non-vendor workflow operates offline.

For an existing MCP session pass the following arguments to `design_synthesize`. POST just the value of `request` to `/v2/synthesize` with the local bearer token for HTTP. Use a fresh project or set `base` to the current revision when changing a request.

```json
{
  "request": {
    "project": "x2-prototype",
    "requirement": {
      "kind": "swerve_base.v1",
      "width_in": 27,
      "depth_in": 27,
      "include_vendor_step": true
    }
  }
}
```

* `equipment_catalog` or `GET /v2/catalog` exposes `wcp_x2`. The width and depth each accept 24–34 in in eighth-inch increments. These bounds describe the generator and do not imply competition eligibility.
* `screen_only` evaluates three plain stock sizes before CAD. The lowest frame mass meeting all specified limits wins. To build only the frame and shop data, omit `include_vendor_step` or set it to false. The [example runner](../examples/swerve_runs.py) without `--detailed` refreshes the frame fixture.
* `bundle.swerve` carries the purchase list, independent load cases, shop checks and optional detailed verification. Use `bundle.handle` with `artifact_read` or `POST /v2/artifact`. Decode each returned base64 chunk, follow `next_offset` to null, and check the complete SHA-256 against `bundle.sha256`. Files of 16 MiB and up also authenticate each touched 1 MiB block during transfer.
* `revision_build` regenerates matching manufacturing data. An arbitrary feature edit detaches the swerve inputs and leaves an editable generic graph. Resynthesize with updated requirements for a new manufacturing packet.
* `design_inspect` reads the signed `inspection.json` plan. Enter measured values and absolute uncertainties for tube lengths, diagonals, hole extremes, offset and bolt projection. Label simulated samples accordingly. Missing readings remain incomplete.
* `drive.json` inside the bundle gives module poses, motor ratios and nominal wheel diameter. Robot coordinates use forward and left in metres from the frame center. Measure rolling radius, steering offsets, inversions and coupling before using the design on hardware.

## Evidence and limits

Outpace creates the tubes, through holes, gussets and cylindrical screw envelopes. The [WCP drawing](https://wcproducts.info/files/frc/drawings/Web-WCP-1701%20-%20Swerve%20X2%20%28Tube%20Mount%29.pdf) and [mounting guide](https://docs.wcproducts.com/welcome/gearboxes/wcp-swerve-x2/applications/tube-mounting) define the interface. The X2 plate sits below the tubing and the custom gusset on top. WCP’s Y-up module is rotated into the chassis frame and repeated by quarter turns. For each module, ten tapped centers at 12.7 mm pitch match the through-hole pairs and gusset. The DXFs are reimported, compared with the STEP sections and checked for full-depth clearance.

The detailed path uses [WCP’s STEP](https://wcproducts.info/files/frc/cad/WCP-1701%20-%20Swerve%20X2%20%28Tube%20Mount%29.STEP). OpenCascade reported two invalid motor solids. Outpace rebuilds each from its outer shell, omits thirteen tiny internal shells per motor and checks that exterior bounds did not change. This adds about 67.31 cubic millimetres per motor. Use the supplier originals for internal details. The frame and vendor bodies stay separate. The readback counted 408 valid solids. The 40 screw-to-tap contacts have a known modeled overlap between the screw major diameter and the tapped minor diameter. Other positive-volume frame-to-module intersections reject the design. Internal supplier contacts and harnesses are outside this check.

The screw tips project 3.175 mm nominally. Outpace bounds the radial distance of every imported body projecting below the mounting flange using 16 supporting planes. Dividing the largest support by cos(11.25°) bounds all azimuth angles for the supplied wheel pose. The resulting 59.513 mm radius leaves at least 14.27 mm to the nearest projecting screw shank in this model. See the [detailed fit report](../examples/swerve/results/vendor-fit.json). Confirm actual fastener length, usable threads and clearance throughout travel before power.

The example uses two separate illustrative static cases.

1. A 500 N center load on a simply supported rail with a 69 GPa elastic modulus and the drilled section applied throughout. The three wall options give 0.729, 0.517 and 0.409 mm sag. Only the 0.125 in wall meets the chosen 0.45 mm limit. The predicted bending stress is 18.30 MPa.
2. A 300 N lateral load in the flange plane at the steering axis. Outpace solves an equal-stiffness bolt group for the worst in-plane direction, intact and with each screw omitted in turn. Peak modeled fastener force is 71.87 N. `loads.json` records nominal shank shear and single-wall bearing. The projection of a wheel load through a vertical lever arm is outside this case.

Neither case establishes impact durability or the load rating of a robot. Validate tube crushing, local stresses, thread pullout, preload, tipping moments, vibration, fatigue and retention. Confirm fit and current competition rules with the team before fabrication. The film illustrates assembly order and final poses. It does not prove a feasible insertion trajectory.
