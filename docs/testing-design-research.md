# Test the first design conversation

Start with the problem in a customer's words. Leave measurements, search terms, anticipated answers and source links out of the message. Keep real constraints someone would know, such as a model name or season. If someone volunteers a measurement in an actual project, keep it.

## Run five fresh projects

The [live test](../desktop/tests/research_cases_mcp.py) needs macOS, Swift, the repo's Python environment with MCP installed, an Outpace app and a signed-in Codex account. Each run uses live searches and subscription capacity. It can take several minutes per project.

```sh
python desktop/tests/research_cases_mcp.py --live --output "$HOME/Outpace-research-before"
python desktop/tests/research_cases_mcp.py --live --app /path/to/Outpace.app --output "$HOME/Outpace-research-after"
```

Use a new directory for each run. Pass `--case lift` to limit a run to one case. Use the same Swift UI sources, account, model, effort and research settings on both sides for a prompt comparison. The isolated native host uses the chat from the checkout and the engine in the selected app. It submits exactly one message through MCP, samples what is visible in chat and reads the transcript and saved brief through MCP. It never clicks Apply or gives the agent a follow-up. The local results include project data. Keep them private.

## Read the results

Use `summary.json` for the time to the first choice, total turn time, brief presence and visible CAD. Check each case's `result.json` for the original transcript, saved evidence, any preview and outstanding checks. A first choice is the first card with tappable directions. A visual decision can precede a finished brief by minutes.

Read the actual sources before marking a fact verified. Review the following independently.

- **Identification** — Are the product, version and use conditions right? Does the agent label an uncertain match?
- **Interfaces** — Did it locate both working features, state their reference surfaces or show how load, motion or flow passes between them?
- **Carryover** — Can someone build from the saved brief with traceable units, reference links and visible unknowns? Does a staged preview respect those limits?
- **Next test** — Does the proposed test address the main failure without asking the user to engineer the answer? Check that a CAD fit does not turn into a claim about physical performance.
- **Cost of the change** — Compare time to a useful choice, time to completion, lost or gained images and any tool failures. Repeat before making a speed claim.

The five starting questions cover alignment, grip and force, competition rules, connector access and cooling, and overflow when storage is full. Keep this evaluation separate from the model input. A well-supported decision to defer CAD can be an appropriate result.
