# Outpace 0.19.98 installation checks

Build 119 was tested on an Apple silicon Mac. See the [connection guide](connect-agent.md). Use your own account and check its usage and overage settings.

| Check | Result |
| --- | --- |
| Download | The public ZIP and checksum matched the notarized package byte for byte. Code signing, ticket stapling and Gatekeeper checks passed on the extracted app. |
| Setup | From separate temporary home directories, the built-in installer installed Codex, Claude Code and Antigravity CLI. Each managed client reported signed out. |
| Engineering libraries | From an empty cache, the engine loaded its libraries, compiled a feature graph, measured a 24 mm³ test solid and opened a MuJoCo model. The viewer check processed two 212-part examples. |
| Existing Mac | Updating one copy from 0.19.97 reopened the setup screen. All three provider profiles remained signed out. |
| Privacy | A package scan found no personal project or provider login. Flagged strings were checked against the vendor GitHub CLI, an encoded demo and a library key-format marker. |

These checks used isolated profiles on one Mac. They did not test sign-in by a new paying subscriber, measure a specific starter plan's quota or validate a physical design.

## Earlier tester build 0.19.93

Build 114 was tested on one Apple silicon Mac with separate workspaces. See the [connection guide](connect-agent.md).

| Check | Result |
| --- | --- |
| Public download | The signed-out download matched the local ZIP and checksum byte for byte. The extracted app passed signature, stapled ticket and Gatekeeper checks. |
| Registration | Three disposable profiles registered the local app. Each returned 248 tools, a structured connection response and a viewer status. Expired or reused checks failed. |
| Credentials | An empty Codex home started signed out. A disposable API key worked against the local test endpoint. No provider key, account file or personal project was found in the release archive. Some compiled dependencies retain build-machine paths. |
| First launch | With an empty Codex home, a failed check kept setup open. Claude Code opened the in-app composer. Switching to Gemini kept chat and the viewer available. |
| Project handoff | An external MCP request supplied the plate dimensions. Each in-app client received the same follow-up without numbers and used the scoped MCP tools to build one preview. |
| CAD | Codex, Claude Code and Gemini produced identical STEP geometry after removing the export timestamp. The plate measured 80 × 45 × 8 mm with a centered 6 mm through-hole. |
| Timing | These single parallel trials used Codex Terra, Claude Code and Antigravity. Trace durations were 22 s, 23 s and 84 s respectively. Gemini retried three failed calls. A single trial cannot establish typical speed. |
| Scope | A second project and a different branch stayed out of shared context in the regression tests. |

To repeat the handoff, run the following from the checkout with the installed clients signed in. This uses live provider calls and can incur charges. The script creates a temporary project for each client, sends the dimensions through MCP and calls the same chat process as the composer. It reports elapsed time and compares the STEP files after removing timestamps.

```sh
python desktop/tests/provider_handoff.py /Applications/Outpace.app --live codex claude gemini
```

The checks below describe the preceding release. This machine used existing accounts. No new paid account was created.

## Outpace 0.19.92 installation checks

Build 113 was tested on one Apple silicon Mac. The [setup guide](connect-agent.md) explains how to connect your own client.

| Check | Result |
| --- | --- |
| Release ZIP | The public ZIP matched the notarized package byte for byte. Its extracted app passed signature, stapled ticket and Gatekeeper checks. |
| First launch of engineering tools | With an empty component cache and workspace, the downloaded libraries passed verification. The bundled engine ran a CAD and physics check. The packaged MCP server built a sample assembly and handed its 3D result to the viewer. |
| Three client configurations | The setup commands wrote to temporary user profiles. Each stored command launched the packaged app over stdio, listed 247 MCP tools and answered a read-only viewer query. |
| Live connected clients | Using existing signed-in accounts, Codex, Claude Code and Gemini in Antigravity each called Outpace and built the same [fixture](../examples/synthesis/lab.json) in a separate workspace. All three produced the same design revision. The STEP geometry matched after excluding the export timestamp. |
| API key isolation | A new Codex profile started signed out and stayed signed out after registering the app. Codex then stored a disposable test key. A local test endpoint verified that credential and requested a read from the real app. The result returned to the client. The key was absent from the CAD workspace and MCP settings. The test signed out and removed its temporary home. |
| Package contents | Scanned the extracted app and inspected ZIP entries. Four generic token alerts were recorded demo turn IDs generated by [the report writer](../mccad/studio/report.py). No user credential files, personal project folders or provider keys were found. |

These checks used temporary homes on the same Mac. They did not cover a second physical Mac, a brand-new paid provider account, actual billing for another user or every MCP tool. The API-key test uses a local Responses fixture. It does not send a provider key to OpenAI. Outpace’s own Agent mode requires a ChatGPT sign-in through Codex.

## Repeat the client checks

With the Python dependencies from this checkout, the three official client CLIs and the Mac app installed, run the following from the repository root. No real key is required.

```sh
uv run --locked python desktop/tests/agent_setup.py /Applications/Outpace.app
uv run --locked python desktop/tests/agent_key.py /Applications/Outpace.app
```

The second check starts a loopback server on an ephemeral port. It uses a temporary Codex profile, a randomly generated credential and a read-only viewer query. If your CLI sends compressed requests, the test requires the zstd command.
