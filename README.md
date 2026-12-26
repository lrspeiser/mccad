<img align="right" src="website/assets/outpace-icon.png" width="80" alt="Outpace app icon">

# Outpace

**Describe a design, change it on the model, and get a file you can make.** Outpace is a Mac app for working on mechanical parts and assemblies in conversation. The chat and the 3D view share a project, so you can point to a feature, ask for a change and inspect the next version.

**[Download Outpace for Mac ↓](https://github.com/lrspeiser/outpace/releases/download/mac-v0.19.100/Outpace.zip)** · **0.19.100** · Apple silicon · macOS 14 or later

[Release notes](https://github.com/lrspeiser/outpace/releases/tag/mac-v0.19.100) · [SHA-256](https://github.com/lrspeiser/outpace/releases/download/mac-v0.19.100/Outpace.zip.sha256) · Apple notarized · 160 MiB

[Watch the tutorial](#watch-the-tutorial) · [Connect your agent](docs/connect-agent.md) · [Try a sample design](examples/sensor-fixture.mccad) · [Browse the examples](EXAMPLES.md) · [Build from source](#run-the-engine-from-source)

## Watch the tutorial

**[Design a phone lift from scratch](https://outpace.is/#tutorials)**. Follow a real Outpace session, starting with a charging problem and no measurements. See the sources, switch the proposed lift on and off, check contact in 3D and circle a change. Use Bambu Studio to slice the plate locally and review the result in Outpace.

[![The folded phone and its lift in Outpace](website/assets/phone-lift.jpg)](https://outpace.is/#lift)

Choose **Pause after each step** to follow along. The player shows the words to copy into Outpace. This recording uses ChatGPT with Outpace 0.19.98. Waits are shortened. Your results may vary.

### Try another walkthrough

| Skill and example | What to look for |
| --- | --- |
| [Assembly fit · Robot battery](https://outpace.is/#chassis) | Check the straps against the chassis braces. |
| [CAD conflicts · Sensor mount](https://outpace.is/#fixture) | Compare the interfering plates and the corrected model. |
| [Motion studies · Pickup arm](https://outpace.is/#motion) | Watch the roller approach the tube and identify what still needs testing. |
| [Electrical wiring · Desk lamp](https://outpace.is/#wiring) | [Open the unwired STEP file](https://outpace.is/assets/Desk-lamp.step). Ask for both leads and see what gets in the way of the book. |
| [Simulation tools · Foot pedal](https://outpace.is/#sim) | Try pressing harder, then lower the stop. See which change gives the pedal more travel and check the Pymunk inputs. |
| [Purchasing · Bill of materials](https://outpace.is/#bom) | Locate a washer in CAD, compare one press with ten and find the one-press CSV. |
| [Assembly instructions · Flower press](https://outpace.is/#assembly) | Check the bolt entry side, tool choice, washer and seated wing nut. |
| [Multi-user projects · Written guide](https://outpace.is/#team) | Share a design, invite a teammate and review changes. |

[Watch the MP4](https://outpace.is/assets/phone-lift.mp4) · [English captions](https://outpace.is/assets/phone-lift.vtt) · [Robot assembly](https://outpace.is/#chassis) · [Clearance check](https://outpace.is/#fixture) · [Motion study](https://outpace.is/#motion)

<img align="right" width="40%" src="website/assets/robot-assembly.png" alt="Example robot chassis showing the frame, wheel modules, battery and electronics">

## Start with a part

1. Unzip **Outpace.zip**, drag **Outpace.app** into **Applications** and open it. The app downloads engineering libraries as needed, so the first solid may take longer.
2. Choose **ChatGPT**, **Claude** or **Gemini**. If Outpace offers **Install**, use it to add the provider's client. Sign in with your own account and click **Check connection and start**. [Setup guide](docs/connect-agent.md#start-inside-outpace)
3. Try this request.

> My folding iPhone sits too low to charge in my Model Y. I don't know the measurements. Can you look up how they fit and help me make a little lift I can print?

<br clear="right">

For a personal subscription, try **Optimize for plan** in the chat quality menu. It uses lighter models for routine work and higher effort for design checks. [How usage and model choices work](docs/connect-agent.md#choose-the-effort-for-a-design)

## Change the design in context

| In the workspace | What to look for |
| --- | --- |
| Read the first research findings. | Check that Outpace identified your phone, case and charging tray correctly. A maker’s example can suggest a trial height. The coil position in your own car still needs checking. |
| Tell Outpace “Let's try one removable bar. I don't have a ruler. Pick a sensible first size for a test print and show me the model.” | Try the two positions in the sketch, then check how the supports touch the phone in the model. |
| If a contact check fails, ask “Is that gap real or just rounding? Can you check it without changing the shape again?” | Read the rerun and check what is still unverified. |
| Once chat is idle, choose **Drawing → Mark up view**, circle the dip, then type “Make this scoop a little deeper for my finger. Keep the phone at the same height.” | Click **Generate with chat**. The sketch stays on that message. Use **Pin** only if you want to keep sending it. |
| Say “Print it.” | Open **Make** from the reply. Inspect the selected version, printer, filament and plate layout before slicing. Sending a job to a printer is a separate step. |

A printed sample still needs fit, retention, temperature and charging checks. A CAD preview alone cannot establish that it will work in the car.

## Use the agent you already have

Chat in Outpace with your own [Codex](https://developers.openai.com/codex/cli/), [Claude Code](https://code.claude.com/docs/en/quickstart) or [Antigravity CLI](https://antigravity.google/cli) account. Your provider’s usage limits and charges apply. [Using an API key](docs/connect-agent.md#use-your-own-api-key)

To work from another app too, choose **Projects → … → Connect agent…**, expand **Also work from** and follow the [MCP setup steps](docs/connect-agent.md#continue-in-your-other-app). In chat settings choose **Copy project for another chat** to continue the current design. Outpace shares project updates and tool results. Private conversations in other apps stay there unless posted to the project.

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
