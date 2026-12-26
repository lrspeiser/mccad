# Mixtape STEP round-trip verification

[Watch the readback milestone](../examples/milestones/13-step-readback.mp4) · [Open the assembly editing guide](assembly-edit.md)

The earlier report flagged six Kraken X44 occurrences as new STEP failures. It checked the original body definitions at their local origins and checked the reopened STEP at installed poses. I reproduced the flags on the original X44 bodies in the six original poses. Matching local checks before and after export found zero new failures. Matching installed checks also found zero. The same part can pass the local OCCT check and trigger a flag with its original rotation applied. None of the motor geometry was healed or replaced.

| Full single-turret STEP check | Before export | After export |
| --- | ---: | ---: |
| Solids | 1,495 | 1,495 |
| Placements flagged with the body at its local origin | 21 | 21 |
| Placements flagged at their installed world pose | 27 | 27 |

The 21 intrinsic failures are present in retained source definitions. All six pose-sensitive flags are on two source definitions, `42_0` and `373_0`. All 20 new solids pass. The largest bounds difference is 0.000074 mm. The largest relative solid-volume difference across the assembly is 0.000259, or about 0.026%. Face and edge counts match. The flattened STEP transfer path independently returned the same 1,495 solids and the same 27 pose flags. Both readers use OpenCascade.

[Occurrence-based readback](../examples/assembly-edit/results/mixtape-step-readback.json) · [Flattened readback](../examples/assembly-edit/results/mixtape-flat-readback.json) · [Fixture readback](../examples/assembly-edit/results/fixture-readback.json) · [Generic edit on the full robot](../examples/assembly-edit/results/robot-edit-readback.json)

## Reproduce the result

Use the exact [Team 971 source snapshot](mixtape.md#which-machine). Install it and derive the single-turret package with the current version. Outpace now verifies coordinates against named occurrence IDs and checks the reopened hierarchy. A separate fallback report can use the flattened import path and closest unused world bounds. That report loses instance identity when bodies have identical bounds. The XDE report is the authority for individual parts.

```sh
uv run --locked --extra motion python -m mccad.imports --derive "$src"
uv run --locked --extra motion python -m examples.mixtape_runs out/mixtape
uv run --locked python -m examples.check_step_flat out/mixtape/single.step out/mixtape/single-tree.json out/mixtape/flat-check.json
```

The packaged 1,495-placement correction uses the installed 0.12 cache. Fresh imports preserve four additional detached shells alongside the solids in the Team 971 assembly. The replay with those surfaces reopened 1,499 placements and the same 1,495 solids. It matched the original installed flags and introduced zero validity failures. [Surface-preserving readback](../examples/assembly-edit/results/mixtape-fresh-readback.json)
