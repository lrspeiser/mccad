# Connect Outpace to an agent on your Mac

**Want to type in Outpace?** Sign in to [Codex](https://developers.openai.com/codex/auth/) with ChatGPT and choose **+ New**. Outpace finds the local Codex executable, including the one bundled with ChatGPT for Mac. You can skip external setup. Model availability and usage depend on your account. You can also open an existing design without a model.

**Want to type in a different app?** The installed Outpace application is also a local [MCP server](mcp-hooks.md). The agent calls its CAD tools and can present results in the Mac window. Keep using the chosen client to chat. Its conversation history stays in that client. Connecting Claude or Gemini does not change the model behind Outpace’s own composer.

## Let your agent handle setup

1. Move **Outpace.app** to **Applications** first. Open it, then sign in to your preferred agent using its official client.
2. In Outpace 0.19.92 or later, choose **Projects → … → Connect agent…**. Select your client and click **Copy setup instructions**. Paste into the agent on the same Mac.
3. Review the proposed command. It adds a user-level server, available across projects. If you already have an entry named `mccad` or `outpace` pointing to the same app, reuse it. Check before replacing a different entry.
4. Start a new agent conversation. Paste the test below and approve the read when prompted. If you used an existing server name, substitute that name.

> Use only the Outpace MCP tool viewer_context with an empty request. Tell me whether the viewer is open. Don’t change anything.

A successful call returns `viewer_open`. A value of `false` means the server responded but there is no live viewer in that workspace. Open Outpace and try again. If you get “tool unavailable,” check the client’s MCP list and restart the client.

### Copy this into your agent without opening the setup sheet

> Connect the installed Outpace Mac app as a local stdio MCP server in this client. First check for an existing outpace or mccad entry. Reuse a matching connection and stop if another app owns the name. The executable is /Applications/Outpace.app/Contents/MacOS/McCAD and its only argument is --mcp. Show me the one change before applying it. Preserve my other servers and permissions. Tell me if I need to reopen this conversation. Test only viewer_context with {"request":{}}.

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

For API billing, use an **external client**. The Outpace chat box requires a Codex login with ChatGPT. Registering an MCP server does not sign you in, copy anyone’s credentials, transfer a subscription or configure billing.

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
