# Mac pilot qualification

The downloadable [0.19.0 pilot](mac-0.19.md) adds Finder opening and a bundled Metal runtime. The record below captures the original 0.18.0 qualification.

The 0.18.0 pilot was tested on one Apple silicon Mac running macOS 27.0.1. Both the 0.17.0 and 0.18.0 signed app bundles ran against a fresh test workspace. The new app discovered the existing project in place, restored a saved `.mccad` into a separate workspace, and rebuilt exact STEP while outbound network access was blocked. The release script submits a Developer ID build to Apple, staples an accepted ticket, and checks Gatekeeper on the finished app and an extracted distribution ZIP. [Apple notarization workflow](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)

Apple accepted build 18. The stapled ticket validated and Gatekeeper reported a notarized Developer ID on the app extracted from the distribution ZIP. The release record identifies the tested build and ZIP by their hashes. [Pilot release record](../examples/mac-pilot-release.json)

## Recorded CAD and connector checks

| Check | Observed result |
|---|---|
| Packaged engine and native viewer | The bundled engine built the fixture. SceneKit opened two 212-occurrence robot samples and detected three preview overlaps per sample. |
| In-place workspace upgrade | 0.18.0 read the exact revision created by 0.17.0 from the same workspace. |
| Offline archive restore | A separate workspace reopened the original saved revision with two valid STEP solids and a 27 mm service gap. |
| Interrupted edit | The 80 mm plate preview was blocked for interference. The process was killed after producing a valid 60 mm preview. On restart the head still matched the prior revision and the same signed preview committed successfully. |
| Accepted CAD readback | The exported assembly matched the signed manifest. A separate CadQuery STEP read recovered two valid solids and the 15 mm repair clearance. |
| Stdio compatibility | MCP protocol `2025-11-25` negotiated through Python MCP SDK `1.30.0` using the packaged `Outpace --mcp` entry point. |
| Private HTTPS compatibility | Two packaged MCP bridges used the test certificate and scoped roles against one team service. Clients received identical archives. The stale write returned `409`, and revoked access returned `401`. Both bridge clients ran on the same Mac. |

The rendered models come from the checked viewer outputs for the original, clashing, repaired and restored CAD. [Watch the 26-second replay](../examples/milestones/45-mac-pilot.mp4) · [Editable fixture, STEP, GLB and test evidence](../examples/mac-pilot.zip)

## Repeat the checks

### Set up unattended notarization

Outpace uses the `Outpace-Notary` profile in the current user's file-based login Keychain. A logged-in Mac can keep that Keychain open while its screen is locked. This depends on local Keychain policy. Setup leaves Mac security settings and other profiles unchanged.

1. With the signed app in Applications, open [setup-notary.command](../desktop/setup-notary.command) on the unlocked release Mac. It reads the developer team from the signed app.
2. For first use, [create an app-specific password](https://support.apple.com/en-us/102654) named **Outpace Notarization** for the team's developer account. Enter the account email, then paste the new password into Apple's hidden prompt. Keep it out of shell arguments, environment variables, logs and chat.
3. At the prompt, press **Control-Command-Q**. Leave the screen locked for 20 seconds. Unlock it and check Terminal or `~/Library/Application Support/Outpace/Release/locked-check.txt`. Success means Apple authenticated a read-only history request while the Mac was locked. No app was submitted.

Run `/bin/bash desktop/notarize-mac.sh --check` to check the saved profile. Repeat the lock test with `/bin/bash desktop/setup-notary.command --check-locked`. A restart still requires login. If the Keychain locks separately, unlock it locally. A sleeping Mac needs to wake to work. Approval by Apple, app signing and installation are separate steps.

The app-specific password is separately revocable at [Apple Account](https://account.apple.com). The label does not restrict its use to an app bundle. To replace a revoked password, use Apple's [store-credentials command](https://developer.apple.com/documentation/technotes/tn3147-migrating-to-the-latest-notarization-tool) with profile `Outpace-Notary`, `--apple-id`, `--team-id` and `--keychain "$HOME/Library/Keychains/login.keychain-db"`. Omit the password option to receive a secure prompt. Repeat the lock test after replacement.

### Other release profiles

To deliberately select another profile, set `MCCAD_MAC_NOTARY_PROFILE`. Other named profiles retain Apple's data protection Keychain unless `MCCAD_MAC_NOTARY_KEYCHAIN` specifies an absolute path to a file keychain. All notarization operations use the same selection. No automatic fallback to a different account occurs.

When a screen lock masks a data protection Keychain lookup, the release waits up to 12 hours for unlock. Set `MCCAD_MAC_NOTARY_UNLOCK_TIMEOUT=0` to fail immediately. File keychains have independent lock settings. If Apple returned a submission ID, keep the same release directory to resume. Check Apple's history before resubmitting any uncertain upload.

### Qualify the build

Build the current candidate with a Developer ID Application signature. Use separate, previously built app bundles and fresh output directories. The recipe uses the named credentials already stored by `notarytool` in the Mac Keychain. Rerunning notarization with the same app signature and output directory waits on the recorded submission.

```sh
/bin/bash desktop/notarize-mac.sh /path/to/current/Outpace.app /path/to/release
uv run --locked python -m desktop.qualify /path/to/previous/McCAD.app /path/to/current/Outpace.app /path/to/offline-check
uv run --locked python -m examples.team_review --app /path/to/current/Outpace.app/Contents/MacOS/McCAD --output /path/to/team-check
.tools/film/bin/python -m examples.film.mac_pilot /path/to/offline-check /path/to/mac-pilot.mp4
```

The offline test applies the macOS network sandbox to its own subprocesses and probes the policy before running. It leaves the user's network, app installation and projects alone. The crash check covers recovery from an interruption between preview and acceptance. The team test configures its own local HTTPS endpoint.

## Remaining desktop acceptance

Qualify on a second Mac and the oldest supported macOS version. Exercise a real installation and upgrade, interruption during an active build and sustained performance on large assemblies. Test end-to-end keyboard controls, VoiceOver and reduced-motion behavior in the native window. Record compatibility for the intended external chat clients and exercise private HTTPS from separate Macs. These are open checks in APP-05.
