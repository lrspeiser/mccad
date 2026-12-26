# Mixtape digital validation

[32-task status](mixtape-status.md) · [23-second film](../examples/milestones/16-digital-validation.mp4) · [Review without robot access](mixtape-remote-review.md) · [Prototype qualification](mixtape-qualification.md)

## STEP and motion evidence

The complete front, right and top silhouettes had 98.1%, 94.6% and 95.7% mask intersection-over-union against the published Mixtape source after uniform image registration. Both turrets and the intake use the source pose. The independent GLB readback records 2,114 placements, sampled surface distances and the fallback-appearance occurrences. Whole-frame comparison checks silhouettes. The GLB audit checks placement and appearance separately. [Full-frame comparison](../examples/qualification/results/full-frame-comparison.png) · [Registration metrics](../examples/qualification/results/full-frame-comparison.json) · [GLB audit](../examples/qualification/results/mixtape-display-samples.json) · [Onshape source](https://frc971.onshape.com/documents/cabaa0c1c77517916df80783/w/48cb057db38a03cc202ff44e/e/96844befd4591dac162d657b?aa=true)

Agents can call `assembly_sweep` over MCP or `POST /v2/assembly/sweep` over HTTP. Give it an installed STEP source, explicit moving groups, revolute or slider limits, and rectangular keep-outs in the installed world frame. It bounds every pose between the interval endpoints. A disjoint bound clears the scoped keep-out. A candidate goes to a shape-level check. Joint records remain separate from the STEP hierarchy. Each joint is independent, so coupled motion and self-contact need additional checks. [Fixture and robot requests](../examples/qualification/results/digital-joints.json) · [Hierarchical STEP readback](step-readback.md)

The stock turret study uses the controller's commanded limits of −90° to +95° on the right and −95° to +95° on the left. It places the axes at the CAD bearing centers and assumes the installed CAD pose as zero. Hood travel is commanded from 0 to 3.3 inches of leadscrew motion. The linkage angle, actual zero and hard stops, intake and hopper pivots, gate and field envelopes remain open under physical motion qualification. [Team 971 control code](https://github.com/frc971/971-second-robot-2026/tree/c3bedc14824b415637ba21402fa3ab8afb8ff547/src/main/java/frc/robot/subsystems/superstructure) The right and left turret sweeps cleared the opposite station’s analysis post with conservative bounds of 221.9 mm and 208.8 mm respectively. The non-robot fixture cleared the cover keep-out by 23.0 mm and returned candidates at the intended loading obstruction.

## Import and cache performance

| Fixture | Fresh install | Median warm install | Header change rebuild | Geometry cache |
|---|---:|---:|---:|---:|
| Mixtape, 2,114 placements | 9.24 min | 79.5 ms | 14.53 min | 190.07 MiB |
| Optical fixture, 9 placements | 5.76 s | 0.212 ms | 2.31 s | 0.052 MiB |

One timing series was run on this Mac for each fixture. The header change created a new source digest and rebuilt the library. Both GLB checksums and geometry-cache file hashes matched the original for each fixture. Caller and worker peak memory are recorded separately. Timing varied across runs, and a header-only edit currently pays for a full rebuild. The earlier 100-edit runs also showed matched CPU and Metal exact decisions on both fixtures. [Robot cache benchmark](../examples/qualification/results/mixtape-import-cache.json) · [Fixture cache benchmark](../examples/qualification/results/fixture-import-cache.json) · [CPU and Metal evidence](mixtape-qualification.md#source-and-evidence)

## Contact and clearance

Outpace ran **117 dynamic simulations across 39 development cases**. The cases cover both layouts, two intake loads, a brief acceleration, reversal, and cassette preloads. Roller proxies use STEP occurrence IDs and their CAD bounds. The model logs terminal fate, first contact, peak contact, jam location and sampled motion for each ball. Reducing the timestep from 1 ms to 0.5 ms and refining rollers from 16 to 48 facets independently left 26 of 39 cases within 0.15 s with unchanged outcomes across all comparisons. The 13 sensitive cases remain in the report. Neither layout delivered balls in the fine simulations, including the stock positive control. The model needs CAD contact surface refinement and hardware calibration before it can compare real throughput. The reported overlaps come from the MuJoCo contact solver and require physical data to map to foam deformation. [All cases and refinements](../examples/qualification/results/transport-contact-summary.json) · [MuJoCo modeling guide](https://mujoco.readthedocs.io/en/stable/modeling.html)

The largest numerical overlap was 8.05 mm on a cassette preload. The largest overlap in a numerically stable case with a jam was 5.85 mm at a stock pinch roller. Both runs replay from one `qualification_replay` MCP call per case, with case and model hashes, signed motion traces and occurrence IDs. The same file hashes came back from HTTP. [Verified replay requests and checksums](../examples/qualification/results/digital-agent-replay.json)

An exact STEP handoff search screened 289 segments with the selected belt and idler datums fixed. The best path still has a 0.446 mm nominal gap and a −1.854 mm gap after the assumed 2.30 mm allowance. Stock hopper roller `1.11.30.77:0` limits the upstream segment. The downstream guide alone cannot remove that constraint with the sampled layout. Five inherited invalid occurrences stay flagged inside the expanded review band. The cassette stays in review. [Handoff search](../examples/qualification/results/digital-handoff.json)

## Manufacturing evidence

The packet reopens 26 individual solids and matches them one-to-one with the assembly and BOM by dimensions, volume and placement. Four DXFs reopened and matched their CAD profile bounds. The known cassette stock subtotal is 1.565 kg with a CAD center at (−92.75, −85.31, 172.18) mm. Twelve parts still lack a confirmed mass or are reference envelopes. The 4.5 mm through-hole leaves 0.75 mm of material on each side of the nominal 6 mm hanger. Confirm the final attachment stack and load path before releasing the hanger or attachments. [Audit, stock inertia and manufacturing dimensions](../examples/qualification/results/digital-prototype-audit.json)

The integrated local STEP contains 1,479 retained robot occurrences, 10 tray and wall parts and 26 cassette parts. It reopened with unchanged world translations, zero newly invalid bodies and no nominal overlaps between the cassette and the modified tray. The package releases the integrated model for review while preserving the manufacturing and ball-clearance hold. [Integrated readback and file checksum](../examples/qualification/results/mixtape-integrated-readback.json)

## Reproduce the checks

Install the pinned STEP and the non-robot fixture using the documented [assembly import flow](assembly-edit.md). Run these commands with the motion extra. The raw contact path contains the generated MJCF and per-frame traces. The benchmark imports into a new scratch store before testing cache reuse.

```sh
uv run --locked --extra motion python -m examples.digital_joint_checks out/digital-joints.json
uv run --locked --extra motion python -m examples.digital_transport_study "$TREE" out/contact out/contact-summary.json
uv run --locked --extra motion python -m examples.digital_agent_replay out/contact-summary.json out/checked-replays.json
uv run --locked python -m examples.import_cache_benchmark "$STEP" --output out/import-cache.json
uv run --locked python -m examples.digital_handoff_search "$LIBRARY" "$SINGLE_TURRET" "$CASSETTE" out/handoff.json
uv run --locked python -m examples.digital_prototype_audit "$CASSETTE" out/prototype-audit.json
uv run --locked python -m examples.digital_review_assembly "$LIBRARY" "$SINGLE_TURRET" "$CASSETTE" out/review-assembly
```

`TREE` is the installed Mixtape library's `tree.json`. `LIBRARY` is its parent. `SINGLE_TURRET` is the separate Mixtape edit output containing the modified wall and return, and `CASSETTE` is the corrected 26-solid review packet. The original STEP, full private geometry cache and screen captures are kept outside the repository.
