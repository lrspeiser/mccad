# Connect Outpace on your Mac

## Start inside Outpace

1. Drag **Outpace.app** to **Applications**, then open it. Choose ChatGPT, Claude or Gemini. If you already have projects, open **Projects → … → Connect agent…**.
2. Install the indicated client on this Mac and sign in there. Choose **Check connection and start** in Outpace. For Codex this checks your ChatGPT login. For Claude Code and Antigravity it sends a short readiness request using your account. The check includes no project content.
3. Type your design request in Outpace. Chat, markup, CAD and manufacturing tools stay available for all three providers. To change providers, click the provider on the start screen or use chat settings.

If the check fails, open the official client and verify that the account is signed in and has usage available. If the executable lives in a custom directory, choose **Locate** and select the installed `codex`, `claude` or `agy` file. Outpace remembers this selection on this Mac.

## Continue in your other app

Outpace also runs a local [MCP server](mcp-hooks.md). You only need to register it if you want to initiate work from another app.

1. Open **Projects → … → Connect agent…**. Select a provider and expand **Also work from**.
2. Choose **Copy setup instructions**, paste into the chosen client on the same Mac and review the proposed user-level registration. Reuse an existing `outpace` or `mccad` entry if it already points at this installation.
3. If the client needs a new conversation, choose **Copy connection check** and paste it there. The check is specific to the selected client and expires after 30 minutes. For a new one, reopen setup.
4. Open your design in Outpace. In chat settings choose **Copy project for another chat** and paste into the connected agent. This names the current project and branch and asks the agent to read the latest project history and post its results.

An external client can read the project conversation, view CAD and post design updates. Outpace shows those updates and supported tool results. Messages the client never posts, unrelated chats and its private session state stay outside the project. If a result seems missing, ask the client to use `workflow_activity_append` for its summary and `desktop_present` for its CAD.

To check the connection without changing a design, send this in the external client.

> Use only the Outpace MCP tool viewer_context with an empty request. Tell me whether the viewer is open. Leave the project unchanged.

A value of `false` means the server answered but found no live viewer in its workspace.

## Terminal alternative

Use **one** command. The user-level setup requires the corresponding CLI on your PATH. `McCAD` is the executable inside Outpace. There’s only one app to install.

### Codex

[Install Codex](https://developers.openai.com/codex/cli/) and sign in with ChatGPT. [Codex MCP guide](https://developers.openai.com/codex/mcp/)

```sh
codex mcp add outpace -- '/Applications/Outpace.app/Contents/MacOS/McCAD' --mcp
```

### Claude Code

[Install Claude Code](https://code.claude.com/docs/en/quickstart) and [sign in with your Claude account](https://code.claude.com/docs/en/authentication). Check which account or API billing mode the client is using. [Claude Code MCP guide](https://code.claude.com/docs/en/mcp)

```sh
claude mcp add --scope user outpace -- '/Applications/Outpace.app/Contents/MacOS/McCAD' --mcp
```

### Gemini in Google Antigravity

Install [Antigravity CLI](https://antigravity.google/cli), sign in with Google, and select an available Gemini model. Google [directs consumer Gemini CLI users to Antigravity](https://developers.google.com/gemini-code-assist/docs/deprecations/code-assist-individuals). [Antigravity MCP guide](https://antigravity.google/docs/mcp/)

```sh
agy mcp add outpace -- '/Applications/Outpace.app/Contents/MacOS/McCAD' --mcp
```

## Use your own API key

Keep credentials in the official client. Outpace uses the account configured in Claude Code or Antigravity. To use API billing, first set it up in that client and check which account will be billed. The in-app Codex route checks for a ChatGPT login. To use an OpenAI API key, use external Codex with MCP. Registering the server does not change billing.

For example, a new user with an OpenAI API key and [Codex CLI](https://developers.openai.com/codex/auth/) can run the following in the default macOS Terminal shell (zsh). This changes the active Codex login. Skip it if you want to keep using your ChatGPT sign-in. API usage is billed separately.

```zsh
read -rs 'outpace_key?OpenAI API key (hidden): ' && printf '%s\n' "$outpace_key" | codex login --with-api-key
unset outpace_key
codex login status
```

Type the key only at the hidden local prompt. Codex manages the credential. Then run the [Codex connection command](#codex) once and use the [test prompt](#let-your-agent-handle-setup) in a new **Codex** conversation. If already connected, only the sign-in and test are needed. To return to subscription use, sign back in with ChatGPT in Codex.

Claude Code and Antigravity users should manage authentication in those clients. A provider key is specific to that provider. Never add a secret to the Outpace command, the MCP JSON, a GitHub issue or a chat message.

## Make the first design appear

> Use Outpace to create a small mounting plate for a sensor. Make it 80 × 45 × 8 mm with one centered 6 mm through hole. Show the result in the open Outpace window and report the measured dimensions. Keep my existing designs unchanged.

If a client returns a file but the window does not change, ask it to present the result with `desktop_present`. Check **Projects → … → Workspace settings → Follow agent** in Design. If it has no signed viewer bundle, ask for a preview first. Some clients show only a subset of tools until asked to search for a tool by name.

## Access and removal

The app uses the same local workspace for the window and MCP. The external client can request project data and edits. Keep approval prompts enabled and review the requested scope. Chat requests can send project context to the provider. Check your active sign-in, quotas and charges in that client. Outpace does not import subscription tokens. Do not paste keys into chat.

To disconnect a server you added here, use the client’s MCP settings or run the corresponding command below, then restart the client. This leaves your CAD projects in place.

| Client | Remove only the outpace entry |
| --- | --- |
| Codex | `codex mcp remove outpace` |
| Claude Code | `claude mcp remove --scope user outpace` |
| Google Antigravity | `agy mcp remove outpace` |

For JSON-based clients, use **Other MCP clients → Copy configuration**. This preserves the original `mccad` server name. If you moved or renamed the app, regenerate the configuration from its final location.
