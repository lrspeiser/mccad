# McCAD for Mac

McCAD for Mac is a native review window for the local CAD engine and an MCP-capable chat client. Install one app on an Apple silicon Mac. The app bundles the Rust model compiler, Python, OCCT/CadQuery, MuJoCo and the MCP server. The included robot designs work offline. The vendor-detail option uses the separately pinned WCP STEP.

## Connect your chat

Open **Connect agent** to copy the local MCP configuration for your chat client. It launches the app executable with the `--mcp` argument. Your chat client remains the place where you describe what to design. McCAD's native window opens results automatically while **Follow agent** is on.

The [in-app chat plan](chat-providers.md) tracks subscription-backed connections for typing directly into McCAD. The [primary CAD roadmap](roadmap.md) covers the viewer and editor features needed for daily use.

The engine and viewer share the same McCAD workspace under `~/Library/Application Support/McCAD/Workspace`. A local MCP session can use `desktop_present` to bring a signed viewer bundle forward and highlight specific occurrences. Use `desktop_context` to read the user's selection, translation and possible overlap candidates. The MCP configuration includes the installed app path. Copy the configuration again after moving the app.

Try this prompt once the client is connected.

> Build a WCP X2 cargo robot for a 240 × 160 × 110 mm case weighing 4 kg. Compare a light platform with one limited to 0.35 mm sag. Present both versions in McCAD and highlight the payload platform.

The agent can publish alternatives as revisions or as separate projects. Click a published design in **Designs** to switch between actual models. The two embedded robot revisions let you try the interaction immediately.

## Inspect a revision

Drag the model to orbit, scroll to zoom and click a body or its occurrence in the sidebar. The inspector shows signed design checks, model feature order and supplier quantities. Use **Open CAD** to install a local STEP, IGES or BREP through the bundled importer. Supplier links open the store in your browser.

Translate or hide a selected occurrence to inspect service space. The viewer colors bounding-box candidates in orange and the selection in cyan. Click **Copy change** to give your agent the precise occurrence and CAD-axis offsets. The viewer move is a reversible preview. The agent can use existing McCAD tools to check the exact geometry and publish a new revision. Physical validation stays part of the engineering review.

## Recorded pilot

The pilot test generated a robot through the bundled MCP server and opened it in the app. Moving the cargo 155 mm down in the viewport flagged the battery and its two restraints. The packaged CAD engine confirmed all three interferences in an exact STEP preview. The agent read the viewer state through MCP and published a stiffer platform in the same project. The window opened the new revision and showed 0.209 mm predicted deck sag. The packaged importer also opened the independent optical locator STEP fixture.

## Build and sign

Use an Apple silicon Mac with Xcode command line tools, Rust and uv. The builder resolves the locked runtime and packages it alongside the app. Provide your Developer ID identity through the environment for a distribution-style signature. Code signing keys stay in the system Keychain. [Apple signing guidance](https://developer.apple.com/documentation/xcode/creating-distribution-signed-code-for-the-mac/) · [uv managed Python](https://docs.astral.sh/uv/guides/install-python/)

```sh
MCCAD_MAC_SIGN_ID='Developer ID Application: …' /bin/bash desktop/build-mac.sh /absolute/path/McCAD.app
codesign --verify --deep --strict /absolute/path/McCAD.app
/absolute/path/McCAD.app/Contents/MacOS/McCAD --engine-check
/absolute/path/McCAD.app/Contents/MacOS/McCAD --viewer-check
uv run --locked python desktop/smoke.py /absolute/path/McCAD.app /absolute/path/smoke-workspace
```

The current pilot targets Apple silicon and macOS 14 or later. Apple notarization and multi-Mac validation are separate release steps for broad distribution. [Apple notarization workflow](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)
