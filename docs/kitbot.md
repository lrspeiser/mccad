# KitBot Lab

This is a benchmark and historical walkthrough. The dedicated lab UI was available in the 0.19.25 preview. In 0.19.27 open the example STEP through **Files → Open CAD…** and use the same [project sidebar](design-studio.md) as any other assembly. The benchmark commands and recorded evidence remain available for development.

The useful question for the pit crew is whether the proposed service motion clears the floor. At the specified 220 mm drop, one proposed stand leaves the pack 27.438 mm through the floor. The other leaves 20.562 mm clear. The difference comes from using the full travel specified in the brief.

## Earlier lab walkthrough

1. Select **Battery access**. Drag the slider to the end. The dashed rectangle is the initial battery envelope. The colored rectangle is the moving pack.
2. Click **Export STEP**. Open the two `battery-clearance.step` files under `gpt` and `claude` in Outpace. Each contains the pack envelope and ground slab at the submitted lift. `evidence.json` records the intersection volume or distance measured after reopening the STEP. The failed case has a diagnostic file only.
3. Try **Intake swap** and **Gear change**. Each card shows five checks. Expand the task details for the original response, the numbers used and the prompt hash. Click **Save movie** for a 24-second MP4. The playback clock compresses the explanation into eight seconds per case. The times printed on the cards are the actual individual runs.
4. **New run** starts a separate folder. Live runs use your own signed-in Codex or Claude Code installations and count against provider usage. Only the published text prompts are sent. Recorded results fill unrun lanes in the desktop and are labeled individually. **Time a web answer** supplies the identical brief for a fresh chat, a stopwatch and a response field. Start at Send and stop once the full answer is visible. The desktop keeps a single submission per lane per folder. **Show files** opens the standalone report and raw data.

## Pilot on December 15, 2026

| Change | GPT-6.3 Astra, Codex CLI xhigh | Claude Opus 5.5, incognito web High | Outpace check |
|---|---:|---:|---|
| Team 2046 intake placement | 9.001 s · 5/5 | 8.358 s · 5/5 | +80 mm forward and +80 mm up, 50.8 mm hole spacing |
| Bottom battery service | 9.262 s · 5/5 | 12.055 s · 4/5 | Minimum whole-mm lift is 189 mm. Claude proposed 141 mm |
| Replacement gearing | 13.242 s · 5/5 | 10.254 s · 5/5 | Both selected 19T and 45T, preserving 40.64 mm centers |

Both systems received the same three independent text briefs. Outpace extracted the measurements and turned the responses into constrained CAD concepts. This measures parameter choices under supplied constraints. It does not establish performance on raw STEP interpretation, free-form mechanism design or physical robots. No new weights were trained. The local search has the same measurement table plus a coded feasibility function. Its time excludes CAD preparation and export. It is a reference calculation.

GPT timing spans CLI process launch through completion. Claude timing spans the browser Send action through observation of the complete JSON, with typographic quotes normalized when recorded. Timestamps refer to CLI completion or browser submission respectively. The browser samples include observation latency. The two transports and effort settings differ. Each model had one scored attempt per challenge. Fable 5.2 was quota blocked before returning a proposal and no reset was used. The three results are too few to rank the providers.

## Inputs and assumptions

- The [FIRST resource page](https://www.firstinspires.org/resources/library/frc/kitbot) links the [2026 STEP](https://firstfrc.blob.core.windows.net/frc2026/KitBot/KB-2026-rev.step) and [build guide](https://firstfrc.blob.core.windows.net/frc2026/KitBot/2026-kitbot-build-instructions.pdf). Outpace reads 621 occurrences. The app includes derived measurements and images. To audit the full solids, choose **Import FIRST STEP and inventory**. Outpace checks the SHA-256 before importing.
- The [Team 2046 release](https://www.chiefdelphi.com/t/frc-bear-metal-2046-2025-robot-cad-release/501434) provides the [Bearracuda STEP](https://drive.google.com/file/d/1I0K9taomuksYMKQDAjpI5XGw-cMnoTFW/view?usp=sharing). Install it in the same Outpace workspace for a full recheck. The [2025 study](reefscape.md) describes source issues and the alignment convention. The app carries no third-party source assemblies or credentials.
- **Intake** uses groups 1.3 and 1.6 on a stripped drive frame with bumpers. The screen pairs 284 transferred occurrences with 369 retained ones. The reduced brief represents the 3 mm expanded box test on this grid. Holes come from the two pivot brackets. The adapters are review blanks with two clearance holes each. The receiver plane and transfer limit are study assumptions. A 120.77 mm horizontal gap leaves a bridge to design. This does not verify the load path, actuator motion, tournament legality, 2026 pickup performance or game-piece transfer.
- **Battery** uses the union envelope of occurrences 1.200 and 1.231.28.20. For each of nine lateral offsets, an OpenCascade sweep solid spans the initial pack to the end of the straight drop. The strap and floor plate must be released for service and reinstalled for driving. The predicted fixed clearance rises from 1.347 to 1.674 mm with a +0.5 mm Y shift. The new flat plate uses the six measured fastener locations. This is a layout study only. No physical test has established stand stability, latch access, cable service, plate strength, battery retention or manufacturing tolerances.
- **Drive** models a hypothetical unavailable variant with a substitute gear pair in the same case. The [AndyMark AM14U6 guide, page 3](https://cdn.andymark.com/media/W1siZiIsIjIwMjUvMDEvMDMvMTYvMTkvMTkvNTY2ZWEyNjMtMTFkMi00MGVjLWI1YzQtZmI0NGM2MzlmMGY3L0FNMTRVNl9Vc2VyR3VpZGVfSzI1IEphbiAyMDI1LnBkZiJdXQ/AM14U6_UserGuide_K25%20Jan%202025.pdf?sha=fb9fa1c154f2fbac#page=3) gives the 14T input, 50T cluster and nominal speeds. The STEP labels include 16T and 48T on both sides. The FIRST target is about 12.7 ft/s. The 19/45 option raises ideal speed from 10.02 to 12.69 ft/s with about 21% less ideal wheel torque than the STEP gearing. Check the physical gear count before proposing a change. The STEP export shows pitch cylinders with hex bores. The replay uses schematic teeth.

## Automation

Use the bundled executable or substitute `python -m mccad.kitbot` from the source environment for the executable plus `--kitbot`. The default report without `--sample` never backfills a missing provider.

```sh
app="/Applications/McCAD KitBot.app/Contents/MacOS/McCAD"
"$app" --kitbot --sample --step --out "$HOME/KitBotReplay"
"$app" --kitbot-movie "$HOME/KitBotReplay"
"$app" --kitbot --prompt intake
"$app" --kitbot --live both --step --out "$HOME/KitBotLive"
"$app" --kitbot --record claude --case battery --model claude-opus-5-5 --seconds 12.1 --out "$HOME/KitBotManual" < answer.json
"$app" --install "/path/to/Bearracuda.step"
"$app" --kitbot --measure --render --out "$HOME/KitBotAudit"
```

The last command regenerates the fixed table and CAD renderings from the original files. Use `--source` to provide the pinned local KitBot STEP. The two SHA-256 digests are in `mccad/kitbot/measurements.json`. A different assembly revision requires a new fixture. The Mac build bundles the entire `mccad/kitbot` directory. Developers can run `pytest -q tests/test_kitbot.py` and `swift desktop/verify-kitbot.swift movie.mp4 preview-folder` from the checkout.

The MCP tool **kitbot_trial** accepts a request object. The same request body is available at **POST /v2/robots/kitbot**. Use `brief` for the prompt, `check` with a proposal for scoring or `solve` for the deterministic local reference. These calls never invoke a provider. The following input exercises the failed clearance check over MCP.

```json
{"request":{"case":"battery","action":"check","proposal":{"y":0.5,"lift":141,"small":5.5,"large":7,"remove":[19,26],"retained":1}}}
```
