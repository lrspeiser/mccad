# Connect Outpace on your Mac

## Start inside Outpace

For private repositories, synced folders or CAD exports in 0.19.101 and later, see [project connections](project-connections.md).

### Guided setup

On an Apple silicon Mac, start with your own provider account. You can finish the standard setup without Terminal or an API key.

1. Move **Outpace.app** to **Applications** and open it. **ChatGPT** is selected on first launch. If you already have projects, choose **Projects → … → Connect agent…**.
2. Choose your provider. If the client is missing, click **Install**. Outpace downloads the pinned release from its publisher, checks the digest and Apple signing identity, and saves the client under your user account. This does not change your shell settings.
3. Click **Sign in** and finish in the browser. If you’re already signed in, check which account your client uses before continuing.
4. Choose **Check connection and start**. Then try asking “I’d like a lamp mounting plate with a hole in the middle. Can I see a preview?”

| Choice | Sign in with | What the check does |
| --- | --- | --- |
| ChatGPT via Codex | ChatGPT workspace with Codex access | Checks local ChatGPT login without sending a model message |
| Claude via Claude Code | Claude account with Claude Code access | Sends a short readiness message without any design data |
| Gemini via Antigravity CLI | Google account with access to Antigravity | Sends the same readiness message without any design data |

Provider limits and billing apply. API billing is optional and uses [separate provider settings](#use-your-own-api-key). If verification fails, check account access and quota. Click **Refresh** after changing accounts. Use **Locate** for a custom executable.

### Choose the effort for a design

In the Mac app from 0.19.96, the chat composer starts on **Auto · Best for CAD**. Builds, edits, fit checks and unclear requests use Best. Research and comparisons can use Balanced. Simple navigation can use Fast. Select **Best** to use the deepest single-model setting even for research. It can take longer and use more of your plan.

| Provider | Fast | Balanced | Best |
| --- | --- | --- | --- |
| ChatGPT | Terra 6.1 Low | Astra 6.3 High | Astra 6.3 Max |
| Claude Max or Ultra | Fable 5.2 Low | Fable 5.2 High | Fable 5.2 Max |
| Claude Pro or unknown tier | Sonnet Low | Opus High | Opus Max |
| Gemini | Neon Low | Neon High | Neon Extra high |

From 0.19.98 you can also choose a single agent for a personal subscription.

| Quality | Research and comparison | Design and verification |
| --- | --- | --- |
| Optimize for plan | Sol, Sonnet or Helium at medium effort | Astra, Opus or Neon at high effort |
| Max · $20 plan | Astra Max, Opus Max or Neon Extra high | Same throughout |

**Optimize for plan** also uses low effort for simple navigation. It asks the agent to start with relevant context, reuse saved checks on unchanged geometry and make one targeted repair per attempt. Both modes skip parallel design and quick replies. They work with the connected account. Choosing a model does not change your plan or enforce a dollar cap. Before a long run, check overage settings in the provider account. Outpace blocks known API environment overrides in these modes for Claude Code and Antigravity and requests no Google credit fallback. Other provider settings and simultaneous use can affect charges and available capacity.

Open the quality menu or **Chat settings** during a session to see the latest available personal allowance. A missing window means the client did not supply it. The percentage is for the account across its activities. If every reported window moved at least two points during a turn without resetting, Outpace divides each remaining percentage by the observed drop and shows the smaller number of similar turns. A design or verification turn can use much more than a short question. Opening a teammate's project keeps your own settings and allowance.

The menu remembers your choice. Queued messages keep the setting they had when you sent them. If your account lacks access to the requested model, select **Provider default** to use your client settings. For ChatGPT this also makes the manual Codex model picker available in Chat settings. An external client driving Outpace over MCP controls its own reasoning level.

### What changes with the provider

All three support chat and markup inside Outpace, project history, interactive illustrations, CAD previews, checks and Make tools. Online research depends on the provider and account. You decide which CAD changes to apply. Outpace can resume the provider’s own thread when it can match the account and project. **Start new thread** keeps the Outpace project and its messages.

With Claude and Gemini, new messages wait for the current task. For live steering, Luna quick answers, parallel design, or opt-in Codex memories and connections, use **Chat settings → Connect or change account…** and choose **ChatGPT**. Enable the controls you want under Agent. Changing providers shares the relevant project context with your next provider. Private provider conversations stay separate.

## Start a design with a web link

From Mac version 0.19.100, type your request and a web link in the same project message, then press **Send**. Choose **Open in Codex** or **Open in Claude Code**. The sheet shows the exact text and the website domains before it starts a visible session in Terminal. The selected client needs to be installed and signed in. For other chat providers, select one of these two clients for the link review or use **Send as text** to keep the request with your current provider.

For a private repository, include the exact folder URL. Approve only the GitHub or browser access you want to give the client. The interactive session uses its own connections. It may ask for sign-in or be unable to read a site. Never paste credentials or secret links.

Review the short answer in the original chat. **Continue design with findings** submits your original request and those findings to the project’s selected model. If the source was unavailable or the answer needs a correction, choose **Edit request**. The result becomes project content. Sending a URL as text skips the separate source review. While another task is running, wait to open links or explicitly send as text.

## Hand off a task to Codex or Claude Code

Starting with Mac build **0.19.99 (120)**, choose **+ → Hand off to Codex or Claude…** in the project chat. The action also appears when you type a GitHub URL. Select a client, review the task, then click **Start Codex** or **Start Claude Code**. Outpace opens a separate session using the selected client on this Mac and passes the request through a temporary MCP connection. No clipboard, manual MCP registration or permanent change to your chosen model is needed for this flow. Sign in to the selected client first. Account limits apply.

### Check a GitHub repository

Paste one HTTPS repository link into the task and ask “Which branch is current, what’s the latest commit and what kinds of files are in this repo?” Check the owner and name beside **Share repository summary**, then turn it on for this task.

Outpace uses Git on this Mac to read the default branch, latest commit and file counts by extension. Git must already have access. A browser login alone may not be enough. The summary excludes filenames and file contents. A link to a subfolder or file still requests a summary of the whole default branch. Leave the switch off to withhold this access. Never paste a token or a private sign-in link.

### Work with a signed-in website or a specific file

Select **Open an interactive session in Terminal** before starting. This opens the selected client’s interactive command line with the handoff instructions ready. Use that window for any permission prompts, browser sign-in or additional instructions. The client needs a suitable browser or GitHub connection to use those resources. This mode has the client’s normal tools and permissions, which may reach more than the repository summary. Outpace does not transfer browser cookies.

### Get the answer back

Watch the status above the message box. You can change projects while the client works. The client reads one pending task through `project_handoff` and calls the same tool with a short reply or blocker. A successful reply goes to the originating project, branch and chat. The answer becomes project content and may be shared as future model context. Unrelated conversations stay in the client.

Each branch has one pending handoff at a time. Requests expire after 24 hours. **Restart session** retries an unfinished task and can consume additional usage. **Cancel handoff** revokes the task and stops an in-app session. Stop any separately opened interactive session in its own window. If a client is missing, open **Account settings…** to set it up.

On 0.19.98, use **Chat settings → Copy project for another chat** for native designs and add the task when you paste it into a [connected client](#continue-in-your-other-app).

### Long messages

In builds with handoff, the chat box grows as you type or paste, then scrolls. A message can contain up to 16,000 UTF-8 bytes. For a longer reference in a native design, choose **+ → Attach document or image…** and select a text file or PDF.

## Continue in your other app

Outpace also runs a local [MCP server](mcp-hooks.md). Completing an external connection checks that app separately. Finish the in-app connection check to open the workspace. You only need to register it if you want to initiate work from another app.

1. Open **Projects → … → Connect agent…**. Select a provider and expand **Also work from**.
2. Choose **Copy setup instructions**, paste into the chosen client on the same Mac and review the proposed user-level registration. Reuse an existing `outpace` or `mccad` entry if it already points at this installation.
3. If the client needs a new conversation, choose **Copy connection check** and paste it there. The check is specific to the selected client and expires after 30 minutes. For a new one, reopen setup.
4. Open your design in Outpace. In chat settings choose **Copy project for another chat** and paste into the connected agent. This names the current project and branch and asks the agent to read the latest project history and post its results.

An external client can read the project conversation, view CAD and post design updates. Outpace shows those updates and supported tool results. Messages the client never posts, unrelated chats and its private session state stay outside the project. If a result seems missing, ask the client to use `workflow_activity_append` for its summary and `desktop_present` for its CAD.

To check the connection without changing a design, send this in the external client.

> Use only the Outpace MCP tool viewer_context with an empty request. Tell me whether the viewer is open. Leave the project unchanged.

A value of `false` means the server answered but found no live viewer in its workspace.

## Terminal alternative

Outpace keeps the original executable name inside the Mac app so existing connections keep working. Copy the commands below as written.

Use **one** command. The user-level setup requires the corresponding CLI on your PATH. There’s only one app to install.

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

Type the key only at the hidden local prompt. Codex manages the credential. Then run the [Codex connection command](#codex) once and use the [test prompt](#continue-in-your-other-app) in a new **Codex** conversation. If already connected, only the sign-in and test are needed. To return to subscription use, sign back in with ChatGPT in Codex.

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
