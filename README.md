<img align="right" src="website/assets/outpace-icon.png" width="80" alt="Outpace app icon">

# Outpace

**Describe a design, change it on the model, and get a file you can make.** Outpace is a Mac app for working on mechanical parts and assemblies in conversation. The chat and the 3D view share a project, so you can point to a feature, ask for a change and inspect the next version.

**[Download Outpace for Mac ↓](https://github.com/lrspeiser/outpace/releases/download/mac-v0.19.92/Outpace.zip)** · **0.19.92** · Apple silicon · macOS 14 or later

[Release notes](https://github.com/lrspeiser/outpace/releases/tag/mac-v0.19.92) · [SHA-256](https://github.com/lrspeiser/outpace/releases/download/mac-v0.19.92/Outpace.zip.sha256) · Apple notarized · 159 MiB

[Watch the tutorial](#watch-the-tutorial) · [Connect your agent](docs/connect-agent.md) · [Try a sample design](examples/sensor-fixture.mccad) · [Browse the examples](EXAMPLES.md) · [Build from source](#run-the-engine-from-source)

## Watch the tutorial

**From a chat message to a sliced part in 2 minutes 54 seconds.** Make a lift for a folding iPhone on a Model Y charger. Circle the edge, ask for a deeper scoop, compare the two versions, then check the layers in Bambu Studio.

https://github.com/user-attachments/assets/588379bc-28c9-4f49-97e0-d5fdf22ed967

[Download the full-resolution video](https://github.com/lrspeiser/outpace/releases/download/mac-v0.19.92/Outpace-Phone-Lift.mp4) · [English subtitles](https://github.com/lrspeiser/outpace/releases/download/mac-v0.19.92/Outpace-Phone-Lift.srt)

**0:10** Start in chat · **0:38** Mark up the model · **1:20** Compare scoops · **1:50** Review the slice · **2:28** Pin a drawing

<img align="right" width="40%" src="website/assets/robot-assembly.png" alt="Example robot chassis showing the frame, wheel modules, battery and electronics">

## Start with a part

1. Unzip **Outpace.zip**, drag **Outpace.app** into **Applications** and open it. The app downloads engineering libraries as needed, so the first solid may take longer.
2. For built-in chat, sign in to [Codex](https://developers.openai.com/codex/cli/) with ChatGPT. Choose **+ New**. Or open the sample design to explore the viewer without a model.
3. Try this request.

> My phone sits too low on a slanted charger. Make a rounded bar that lifts it 10 mm. Start with a width of 60 mm and a depth of 11 mm. Keep it flat on the bottom so I can print it.

<br clear="right">

## Change the design in context

| In the 0.19.92 workspace | What to look for |
| --- | --- |
| Circle the middle in **Drawing → Mark up view**. Ask for a shallow fingertip scoop. | The ends should still support the phone at the same height. The sketch stays on that message. Use **Pin** if you want to send it again with follow-ups. |
| Say “Make that scoop deeper.” | Compare the previous solid with the new one using **Versions**. Check the depth, width and remaining support surfaces. |
| Say “Print it.” | Open **Make** from the reply. Inspect the selected version, printer, filament and plate layout before slicing. Sending a job to a printer is a separate step. |

A printed sample still needs fit, retention, temperature and charging checks. A CAD preview alone cannot establish that it will work in the car.

## Use the agent you already have

You bring your own account. Outpace supplies the local CAD tools through MCP. You can inspect a sample without signing in. Provider limits and charges apply when you use an agent.

| Where you want to type | How to get started |
| --- | --- |
| Outpace | Sign in to Codex with ChatGPT, then start a design. |
| Codex, Claude Code or Gemini in Google Antigravity | Choose **Projects → … → Connect agent…**, copy the setup instructions into that client and approve the connection. [Setup and test commands](docs/connect-agent.md) |
| External client with API billing | [Set up your own key](docs/connect-agent.md#use-your-own-api-key) in the client, then connect it to Outpace. Keep secrets out of chat and MCP settings. |

**Check the connection** in a new conversation in your external client.

> Use Outpace’s viewer_context tool to tell me if the viewer is open. Leave my project unchanged.

The agent can request access to read or change your designs. Review its tool requests. The app ships without provider credentials or personal projects. [How we tested installation and key handling](docs/installation-checks.md)

## Go further

- **Bring an assembly.** Inspect an imported STEP, measure clearances and review [possible mechanisms](docs/mechanisms.md). [Watch a collision check](examples/milestones/54-fixture-study.mp4).
- **Compare alternatives.** [Run a design study](docs/agent-studies.md) or [compare a prototype with measured motion](docs/prototype-studies.md). Check the assumptions and unresolved issues before building.
- **Prepare to build.** Review the [parts list](docs/vendor-bom.md), [tolerances](docs/tolerance.md) and [manufacturing packet](docs/shop-release.md). Verify tooling, materials and supplier information with your shop.
- **Share a design.** Use a [portable project](docs/portable-projects.md) or [private collaboration](docs/distribution-sharing.md). Keep private chat history, provider accounts and manufacturing files out of public repositories.

[Mac guide](docs/mac-app.md) · [MCP tool reference](docs/mcp-hooks.md) · [Engineering walkthroughs](WALKTHROUGHS.md) · [Current limitations](docs/primary-cad-gaps.md)

## Run the engine from source

Install [uv](https://docs.astral.sh/uv/) and [Rust](https://rustup.rs/). From the repository root, run this small lab fixture study. The first run installs dependencies and compiles the model engine.

```sh
uv sync --locked --python 3.11
cargo build --locked --release
uv run --locked python - <<'PY'
from pathlib import Path
from mccad.synthesis import Synthesize, synthesize

request = Synthesize.model_validate_json(Path("examples/synthesis/lab.json").read_bytes())
result = synthesize(request)
print(result["outcome"], result["screen"]["screen_passed"])
if result["bundle"]:
    print("out/v2/" + result["bundle"]["run"])
PY
```

For a local MCP server, run `uv run --locked python -m mccad.mcp`. For local HTTP, set `MCCAD_TOKEN` and run `uv run --locked python -m mccad.http`. [API and revision guide](docs/revisions.md) · [Architecture](docs/architecture.md) · [Engineering models](docs/engineering.md) · [Roadmap](docs/roadmap.md)
