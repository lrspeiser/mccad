# Private design sessions and assembly review

This local experiment tests a question about concurrent CAD work. When ten people see only their own requirements, which conflicts can the CAD kernel catch, and which still need an owner’s judgment?

Ten isolated instances of the same model stand in for designers. They share an empty 720 mm service rail revision. Each selects a position and dimensions for a two-hole test block using one private brief. Some targets deliberately coincide. The common template builds the geometry. No seat sees the other briefs, the review rule or the robot. The test uses separate MCP stores and a subscription adapter with an empty working directory. It does not measure human behavior, enforce security between operating system accounts or exercise a shared cloud document.

## Run locally

Use a fresh output directory and a development environment with the project dependencies, Outpace and an authenticated Codex CLI. The start command launches ten concurrent model turns. Feedback invokes one more private turn for each moved design. These use the signed-in account’s allowance. Every CAD call runs against a separate test store. Keep the same installed executable for the run.

```sh
set -e
APP=/Applications/Outpace.app/Contents/MacOS/McCAD
RUN=$(mktemp -d)
echo "$RUN"
uv run --locked python -m examples.blind_seat init "$RUN/core" "$APP"
uv run --locked python -m examples.blind_team register "$RUN"
uv run --locked python -m examples.blind_team setup "$RUN" "$APP"
uv run --locked python -m examples.blind_team start "$RUN" "$APP"
uv run --locked python -m examples.blind_integrate review "$RUN" "$APP"
uv run --locked python -m examples.blind_integrate integrate "$RUN" "$APP"
uv run --locked python -m examples.blind_team feedback "$RUN" "$APP"
uv run --locked python -m examples.blind_results "$RUN"
```

The first successful submission seals each seat. The collector verifies revision pins, distinct model sessions, tool names and project archive hashes. Integration first tests the combined geometry. A separate trial branch probes an undersized gap when present. A failed solid-interference check should block the proposed commit. The solver keeps each block’s dimensions and the order of the centers, breaking ties by ID. It minimizes total movement along X in integer millimeters, then squared travel, then the ordered centers. It leaves 4 mm at each rail end and 8 mm between blocks. Infeasible layouts stop for review.

The script merges the proposed corrections on disposable branches, rebuilds the result and checks all 45 pairs against the 8 mm rule. A separate client reopens the exported project. The independent feedback pass gives each moved role its original brief, first design and proposed new position. The report also checks whether all held moves could simultaneously return to their original centers. Treat this as a separate sensitivity test. A hold does not itself require a return to that position. The test never publishes an approved engineering revision.

## Replay the two placements against Team 971

The native project models only the test rail. If you have the matching championship robot STEP, use this optional check after integration. The file stays local. The command checks its digest because the rail location assumes that specific coordinate frame. Add `--export` to build and reopen the large combined STEP for review.

```sh
uv run --locked python -m examples.blind_context "$RUN" "$APP" "/path/to/971 Final Championship Robot.step"
```

Compare `robot/first.json` and `robot/merged.json`. The assembly screen checks changed pairs at the final poses and computes exact intersections for overlapping bounding boxes. Inspect unresolved pairs, truncation and source geometry errors. The rail sits above the bumper without attachment hardware. These results cannot establish dynamic clearance, sensing, structural performance or cable reach.

## Read the record

- `plan.json` freezes the assignments and fit rules before launch.
- `results.json` records role briefs, submissions, decisions, timings, first-pass conflicts, merge revisions and measured distances. Private raw logs and session IDs stay in the run directory.
- `review.mccad` and `merged.step` contain the proposed rail. Each seat also has its own `proposal.mccad`.
- The timestamps cover the specified stages independently. The review and geometry checks can overlap. Do not sum stages to infer end-to-end latency.
