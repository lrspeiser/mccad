import SwiftUI

enum ShareCommand {
    static func call(_ operation: JSONObject) async throws -> JSONObject {
        let data = try await DesktopWorkflowCommand.run(["action":"sharing","sharing":operation])
        guard let result = try JSONSerialization.jsonObject(with: data) as? JSONObject else {
            throw ReviewError.invalid("Outpace did not receive a sharing result.")
        }
        return result
    }

    static func grotto(_ operation: JSONObject) async throws -> JSONObject {
        let data = try await DesktopWorkflowCommand.run(["action":"grotto","grotto":operation])
        guard let result = try JSONSerialization.jsonObject(with:data) as? JSONObject else {
            throw ReviewError.invalid("Unable to read the sharing response.")
        }
        return result
    }

    // A background exchange can still hold the lock when the sheet opens.
    // Retry reads only. Never repeat a write on an ambiguous failure.
    static func status(_ repo: String) async throws -> JSONObject {
        for _ in 0..<6 {
            do { return try await call(["action":"status","repo":repo]) }
            catch {
                guard error.localizedDescription.contains("already running for this project") else { throw error }
                try await Task.sleep(for:.seconds(1.5))
            }
        }
        return try await call(["action":"status","repo":repo])
    }

    // Inspect only the local bindings. Never start a network task for an unshared design.
    static func background(_ key: CADProjectKey) -> (String,Bool)? {
        let binding = AppPaths.workspace.appendingPathComponent("grotto/account/session.json")
        if FileManager.default.fileExists(atPath:binding.path) {
            guard let data = try? Data(contentsOf:binding),
                  let info = try? JSONSerialization.jsonObject(with:data) as? JSONObject,
                  info["state"] as? String == "signed_in" else { return nil }
        }
        let folder = AppPaths.workspace.appendingPathComponent("sharing")
        let files = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        for file in files ?? [] where file.pathExtension == "json" {
            guard let data = try? Data(contentsOf:file),
                  let entry = try? JSONSerialization.jsonObject(with:data) as? JSONObject,
                  entry["project"] as? String == key.project, entry["branch"] as? String == key.branch,
                  entry["state"] as? String == "synced", let repo = entry["repo"] as? String else { continue }
            let automatic = entry["auto_sync"] as? Bool == true
            let compute = (entry["device"] as? String).map { $0 == entry["compute_device"] as? String } ?? false
            if automatic || compute { return (repo, automatic) }
        }
        return nil
    }
}

struct ProjectSharing: View {
    let key: CADProjectKey
    let revision: String?
    let title: String
    let received: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State var joining = false
    @State private var session = JSONObject()
    @State private var live = JSONObject()
    @State private var available = [JSONObject]()
    @State private var autoStart = true
    @State private var feature = "outline"
    @State private var dimension = "width"
    @State private var sweep = "80, 90, 100, 110"
    @State private var massStudy = true
    @State private var launchBrowser = false
    private var signedIn: Bool { session["state"] as? String == "signed_in" }
    private var pendingSignIn: Bool { ["pending","starting"].contains(session["state"] as? String ?? "") }
    private var enabled: Bool { live["compute_enabled"] as? Bool ?? details["compute_enabled"] as? Bool ?? false }
    @State private var repo = ""
    @State private var target = ""
    @State private var include = false
    @State private var busy = ""
    @State private var message = ""
    @State private var failed = false
    @State private var username = ""
    @State private var account = ""
    @State private var profile = JSONObject()
    @State private var details = JSONObject()
    @State private var saved = [JSONObject]()
    @State private var invites = [JSONObject]()
    @State private var confirmation = ""
    @State private var pending = JSONObject()

    private var admin: Bool { details["administrator"] as? Bool == true }
    private var approved: Bool { details["approved"] as? Bool == true }
    private var automatic: Bool { details["auto_sync"] as? Bool == true }
    private var linked: Bool { details["project"] as? String != nil }
    private var match: JSONObject? { saved.first { $0["repo"] as? String == repo } }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Image(systemName:"person.2.badge.plus").font(.title2).foregroundStyle(.teal)
                Text("Project sharing").font(.title2.bold())
                Spacer()
                Text(account).foregroundStyle(.secondary)
                if signedIn {
                    Button("Sign out") { connect("sign_out") }.disabled(!busy.isEmpty)
                }
                Button("Done") { dismiss() }.keyboardShortcut(.cancelAction)
            }
            Picker("Sharing", selection:$joining) {
                Text("This design").tag(false)
                Text("Shared with me").tag(true)
            }.labelsHidden().pickerStyle(.segmented).disabled(!busy.isEmpty)
                .onChange(of: joining) { _,_ in selectProject() }
            ScrollView {
                VStack(alignment:.leading,spacing:14) {
                    if !signedIn { loginPanel }
                    else if joining { joinPanel }
                    else {
                        Text(title).font(.headline)
                        if repo.isEmpty { createPanel }
                    }
                    if signedIn && !repo.isEmpty { projectPanel }
                    Divider()
                    Text("Grotto Link is built in. Only approved devices can read a design. Compute is off until you enable it for this Mac and project.")
                        .foregroundStyle(.secondary).font(.callout)
                }.textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading).padding(.trailing,6)
                    .disabled(!busy.isEmpty)
            }
            Divider()
            HStack {
                if !busy.isEmpty { ProgressView().controlSize(.small) }
                Text(busy.isEmpty ? message : busy).foregroundStyle(failed ? Color.red : Color.secondary)
                    .font(.callout).textSelection(.enabled).lineLimit(4)
                Spacer()
            }.frame(minHeight:24)
        }.padding(22).frame(width:600,height:610)
            .task {
                connect("account")
                var tick = 0
                while !Task.isCancelled {
                    do { try await Task.sleep(for:.seconds(2)) } catch { return }
                    tick += 1
                    if pendingSignIn { connect("account") }
                    else if signedIn && approved && linked && tick % 25 == 0 {
                        updateNetwork(automatic || enabled ? "pulse" : "presence")
                    }
                }
            }
            .alert(confirmation,isPresented:Binding(get:{ !confirmation.isEmpty },set:{ if !$0 { confirmation="" } })) {
                Button("Cancel",role:.cancel) {}
                Button("Confirm") {
                    guard let action = pending.removeValue(forKey:"action") as? String else { return }
                    if action=="compute_permission" { updateNetwork(action,pending) } else { perform(action,pending) }
                }
            }
    }

    @ViewBuilder private var createPanel: some View {
        if let revision, key.branch == "main" {
            Text("Share the saved main design, revision history and brief notes in a new private GitHub repository. Each teammate uses their own AI provider and plan. Chats, quotas and draft branches stay on each Mac.")
            Toggle("Include brief attachments, including future uploads",isOn:$include)
            Text("This shares the original documents. Removing access later cannot recall copies already downloaded.").font(.caption).foregroundStyle(.secondary)
            syncOption
            Button("Create private project") {
                perform("create",["project":key.project,"branch":key.branch,"revision":revision,"include_attachments":include])
            }.buttonStyle(.borderedProminent)
        } else {
            Text("Open a saved native design on its main branch to share it. Use Shared with me to receive a teammate’s design.")
        }

    }

    @ViewBuilder private var joinPanel: some View {
        HStack {
            TextField("owner/outpace-…",text:$target).textFieldStyle(.roundedBorder)
            Button("Request access") {
                perform("join",["repo":target.trimmingCharacters(in:.whitespacesAndNewlines)])
            }.disabled(target.isEmpty)
            Button("Refresh list") { discover() }
        }
        syncOption
        Text("Choose an invitation or a private Outpace project. Compare device fingerprints with the owner before approval.").font(.callout).foregroundStyle(.secondary)
        ForEach(invites.indices,id:\.self) { idx in
            let item = invites[idx]
            if let name = item["repo"] as? String, let invitation = item["invitation"] as? Int {
                Button("Accept \(name)") {
                    ask("Accept this GitHub invitation and register this Mac with \(name)?","join",["repo":name,"invitation":invitation])
                }
            }
        }
        ForEach(available.indices,id:\.self) { idx in
            if let name = available[idx]["repo"] as? String, !saved.contains(where: { $0["repo"] as? String == name }) {
                Button("Join " + name) { ask("Register this Mac with " + name + "?","join",["repo":name]) }
            }
        }
        if invites.isEmpty && available.isEmpty && saved.isEmpty { Text("No invitations or shared projects yet.").foregroundStyle(.secondary) }
        if !saved.isEmpty { Text("On this Mac").font(.headline) }
        ForEach(saved.indices,id:\.self) { idx in
            if let name = saved[idx]["repo"] as? String {
                let title = (saved[idx]["project"] as? String)?.replacingOccurrences(of:"-",with:" ").capitalized
                Button(title.map { $0 + "  ·  " + name } ?? name) { select(name) }.buttonStyle(.link)
            }
        }
    }

    @ViewBuilder private var projectPanel: some View {
        HStack {
            Text(repo).font(.system(.body,design:.monospaced))
            Spacer()
            Button("Refresh") { perform("status") }
        }
        if let device = details["device"] as? String {
            Text("This Mac · \(device)").font(.system(.caption,design:.monospaced)).foregroundStyle(.secondary)
        }
        if approved {
            HStack {
                Button("Sync now") { perform("sync") }.buttonStyle(.borderedProminent)
                if linked { Button("Offer via WireGuard") { perform("offer",["seconds":90]) } }
                Text(details["local_changes"] as? Bool == true ? "Local edits" : details["remote_changes"] as? Bool == true ? "Updates available" : linked ? "Up to date" : "Ready to download")
            }
            if linked {
                if let via = details["transport"] as? String {
                    Text("Last transfer · " + (via == "github" ? "GitHub" : "Grotto WireGuard") + (details["include"] as? Bool == true ? " · Includes brief attachments" : " · Attachments stay local")).font(.caption).foregroundStyle(.secondary)
                }
                Toggle("Sync every minute while this design is open and idle",isOn:Binding(get:{ automatic },set:{ perform("automatic",["enabled":$0]) }))
                networkPanel
                Text("Automatic sync shares activity and offers edits directly over WireGuard. GitHub keeps the encrypted copy when the other Mac is offline.").font(.callout).foregroundStyle(.secondary)
            }
            if let conflict = details["conflict"] as? JSONObject, let branch = conflict["branch"] as? String, let rev = details["revision"] as? String {
                Text("Edits on both Macs. Review \(branch) in Projects. Both versions will be retained.").foregroundStyle(.orange)
                HStack {
                    Button("Keep local") { ask("Publish this Mac’s version as the shared design?","resolve",["choice":"local","revision":rev]) }
                    Button("Use incoming") { ask("Replace main with the incoming version and keep local edits on a separate branch?","resolve",["choice":"remote","revision":rev]) }
                }
            }
            if admin { accessPanel }
        } else if !details.isEmpty {
            Text("Waiting for owner approval. Compare the entire fingerprint with the owner, then click Refresh and Sync now.")
            if let root = details["owner_device"] as? String {
                Text("Owner · \(root)").font(.system(.caption,design:.monospaced))
            }
        }
        if match != nil {
            if !linked, let device=match?["device"] as? String, match?["compute_device"] as? String == device, live["compute_enabled"] as? Bool != false {
                Button("Disable compute on this Mac") { updateNetwork("compute_permission",["enabled":false]) }
            }
            if !approved && (match?["auto_sync"] as? Bool == true) {
                Button("Pause automatic sync") { perform("automatic",["enabled":false]) }
            }
            Button("Disconnect this Mac…") { ask("Remove this local link? The design, device key and GitHub copy remain.","disconnect",[:]) }
        }
    }

    @ViewBuilder private var accessPanel: some View {
        Divider()
        Text("Access").font(.headline)
        Text("Invite each GitHub username here, then approve their Mac. Membership in a different repository doesn’t grant access.").font(.caption).foregroundStyle(.secondary)
        HStack {
            TextField("GitHub username",text:$username).textFieldStyle(.roundedBorder)
                .onChange(of:username) { _,_ in profile = [:] }
            Button("Look up") { perform("lookup",["username":username.trimmingCharacters(in:.whitespaces)]) }.disabled(username.isEmpty)
        }
        if let login = profile["login"] as? String, let id = profile["id"] as? Int {
            HStack {
                Text("@\(login) · \(id)")
                Button("Invite") { ask("Invite @\(login) to edit this private project?","invite",["username":login,"github_id":id]) }
                Button("Revoke…") { ask("Remove @\(login) and all their devices from future updates?","revoke",["username":login,"github_id":id]) }
            }
        }
        let requests = details["requests"] as? [JSONObject] ?? []
        ForEach(requests.indices,id:\.self) { idx in
            if let login = requests[idx]["login"] as? String, let fp = requests[idx]["device"] as? String {
                Text("Request from @\(login)").bold()
                Text(fp).font(.system(.caption,design:.monospaced))
                Button("Approve Mac") { ask("Did you verify this fingerprint with @\(login)?\n\(fp)","approve",["device":fp]) }
            }
        }
        let devices = details["devices"] as? [JSONObject] ?? []
        ForEach(devices.indices,id:\.self) { idx in
            if let login = devices[idx]["login"] as? String, let fp = devices[idx]["device"] as? String {
                HStack {
                    Label("@\(login) · \(fp.prefix(16))",systemImage:"checkmark.shield").font(.caption).help(fp)
                    if fp != details["owner_device"] as? String {
                        Button("Remove Mac…") {
                            ask("Stop future access for this Mac? @\(login) keeps GitHub access.\n\(fp)","revoke_device",["device":fp])
                        }.controlSize(.small)
                    }
                }
            }
        }
    }

    private func ask(_ prompt:String,_ action:String,_ params:JSONObject) {
        pending = params
        pending["action"]=action
        confirmation=prompt
    }
    private func select(_ name:String) {
        live=[:]
        repo=name
        details=[:]
        profile=[:]
        message=""
        failed=false
        if !repo.isEmpty { perform("status") }
    }
    private func selectProject() {
        guard signedIn else { return }
        if joining { select(""); discover(); return }
        let active = saved.first { $0["project"] as? String == key.project && $0["branch"] as? String == key.branch }
        select(joining || revision == nil ? "" : active?["repo"] as? String ?? "")
    }
    private func perform(_ action:String, _ extra:JSONObject = [:]) {
        guard busy.isEmpty else { return }
        var params:JSONObject = ["action":action,"confirm":true,"render":true]
        if !repo.isEmpty { params["repo"]=repo }
        if ["create","join"].contains(action) { params["auto_sync"] = autoStart }
        params.merge(extra) { _,v in v }
        failed=false
        busy = action=="offer" ? "Offering for 90 seconds. Click Sync now on the other Mac…" : "Working with \(action == "list" ? "local projects" : "GitHub")…"
        Task {
            defer { if action != "list" { busy="" } }
            do {
                let output = try await (action=="status" ? ShareCommand.status(repo) : ShareCommand.call(params))
                let status = output["state"] as? String ?? ""
                if action=="list" {
                    saved = output["projects"] as? [JSONObject] ?? []
                    busy=""
                    selectProject()
                    return
                }
                if action=="identity" { account = "@" + (output["login"] as? String ?? "") }
                if action=="lookup" { profile=output }
                if action=="inbox" { invites = output["invitations"] as? [JSONObject] ?? [] }
                if action=="status" { details=output }
                if action=="join" || action=="create" {
                    live=[:]
                    details=[:]
                    repo=(output["repo"] ?? params["repo"]) as? String ?? ""
                    invites=[]
                }
                if action=="disconnect" { repo=""; details=[:]; live=[:] }
                let captions = ["linked":"Already linked. Use Sync now to exchange edits.","pending":"Awaiting approval","published":"Published to GitHub","conflict":"Both versions saved. Resolve the conflict before syncing again.","received":"Received design","delivered":"Transfer verified","expired":"Offer expired without a verified receipt","current":"Already up to date","invited":"GitHub invitation sent","approved":"Device approved","revoked":"Access revoked","disconnected":"This Mac is disconnected","automatic":"Automatic sync enabled","manual":"Automatic sync paused","already_member":"Already a member"]
                message = output["message"] as? String ?? captions[status] ?? (action=="inbox" ? "\(invites.count) invitations" : "")
                if let via=output["transport"] as? String, via != "none" { message += " · " + (via=="github" ? "GitHub" : "Grotto WireGuard") }
                if let error=output["render_error"] as? String { failed=true; message += " · " + error }
                if let run=output["run"] as? String, ["received","current"].contains(status) { received(run) }
                if !["identity","lookup","inbox","status","offer"].contains(action) {
                    let links=try await ShareCommand.call(["action":"list"])
                    saved=links["projects"] as? [JSONObject] ?? []
                    if !repo.isEmpty && status != "offline" {
                        details=try await ShareCommand.status(repo)
                    }
                }
                if !approved || !linked { live=[:] }
                if approved && linked && !["identity","lookup","inbox","offer"].contains(action) {
                    live = (try? await ShareCommand.grotto(["action":"presence","repo":repo])) ?? [:]
                }
            } catch { busy=""; failed=true; message=error.localizedDescription }
        }
    }
}

extension ProjectSharing {
    @ViewBuilder private var loginPanel: some View {
        Label("Share designs with GitHub", systemImage: "lock.shield").font(.headline)
        Text("Use one GitHub account to invite teammates, receive designs and connect your Macs. You can always work locally without signing in.")
        if pendingSignIn {
            if let code = session["code"] as? String {
                Text("Enter this one-time code on GitHub. Keep it private.").foregroundStyle(.secondary)
                HStack {
                    Text(code).font(.system(.title,design:.monospaced).bold())
                    Button("Copy code") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(code, forType:.string)
                    }
                    Link("Open GitHub", destination:URL(string:"https://github.com/login/device")!)
                }
            } else { ProgressView("Starting sign-in…").controlSize(.small) }
            Button("Cancel sign-in") { connect("sign_out") }
        } else {
            if let reason = session["message"] as? String { Text(reason).foregroundStyle(.orange) }
            Text("GitHub will show GitHub CLI, included in Outpace. Its standard permissions include private repositories, reading organizations and gists. Review them on GitHub before approving.").font(.callout).foregroundStyle(.secondary)
            HStack {
                Button("Continue with GitHub") { connect("sign_in") }.buttonStyle(.borderedProminent)
                Button("Use existing GitHub CLI sign-in") { connect("sign_in",existing:true) }
            }
        }
    }

    private var syncOption: some View {
        Toggle("Sync and share activity automatically while this design is open",isOn:$autoStart)
    }

    private func connect(_ action:String, existing:Bool = false) {
        guard busy.isEmpty else { return }
        if action=="sign_in" { launchBrowser = !existing }
        message=""; failed=false
        busy = "Checking GitHub sign-in…"
        Task {
            do {
                let info = try await ShareCommand.grotto(["action":action,"confirm":true,"use_existing":existing])
                busy=""
                session=info
                account=(info["login"] as? String).map { "@" + $0 } ?? ""
                if signedIn {
                    launchBrowser=false
                    perform("list")
                } else if info["state"] as? String == "pending" && launchBrowser {
                    launchBrowser=false
                    NSWorkspace.shared.open(URL(string:"https://github.com/login/device")!)
                } else if action=="sign_out" {
                    launchBrowser=false
                    saved=[]; available=[]; invites=[]; live=[:]; profile=[:]; details=[:]
                    repo=""; message=""; failed=false
                } else if info["state"] as? String == "expired" {
                    failed=true
                    message="The code expired. Start sign-in again."
                }
            } catch { busy=""; failed=true; message=error.localizedDescription }
        }
    }

    private func discover() {
        guard busy.isEmpty, signedIn else { return }
        busy="Checking invitations and private projects…"
        Task {
            defer { busy="" }
            do {
                let result=try await ShareCommand.grotto(["action":"shared"])
                saved=result["local"] as? [JSONObject] ?? []
                available=result["projects"] as? [JSONObject] ?? []
                invites=result["invitations"] as? [JSONObject] ?? []
                failed=false
                message=String(invites.count) + " pending invitations"
            } catch { failed=true; message=error.localizedDescription }
        }
    }

    @ViewBuilder private var networkPanel: some View {
        HStack {
            Text("Project activity").font(.headline)
            Spacer()
            if let t = (live["last_sync"] ?? details["last_sync"]) as? Double {
                Text("Last sync " + Date(timeIntervalSince1970:t).formatted(date:.abbreviated,time:.shortened)).font(.caption).foregroundStyle(.secondary)
            }
        }
        let people = live["people"] as? [JSONObject] ?? []
        if people.isEmpty { Text("No recent device activity.").foregroundStyle(.secondary) }
        ForEach(people.indices,id:\.self) { i in
            let person = people[i]
            let here = person["device"] as? String == live["device"] as? String
            HStack {
                Circle().fill(person["online"] as? Bool == true ? Color.green : Color.secondary).frame(width:8,height:8)
                Text("@" + (person["login"] as? String ?? "") + (here ? " · This Mac" : ""))
                Text(person["activity"] as? String ?? "away").foregroundStyle(.secondary)
                if person["compute"] as? Bool == true { Image(systemName:"cpu").help("Available for project studies") }
                Spacer()
                if let t = person["last_seen"] as? Double { Text(Date(timeIntervalSince1970:t),style:.relative).font(.caption) }
            }
            if let t = person["last_edit"] as? Double {
                Text("Last published edit " + Date(timeIntervalSince1970:t).formatted(date:.abbreviated,time:.shortened))
                    .foregroundStyle(.secondary).font(.caption).padding(.leading,16)
            }
        }
        HStack {
            Button("Share activity now") { updateNetwork("pulse") }
            if enabled { Button("Check results") { updateNetwork("compute_status") } }
        }
        Divider()
        Toggle("Distributed compute on this Mac",isOn:Binding(get:{ enabled },set:{ value in
            if value {
                ask("Allow approved devices in this project to request limited numerical studies on this Mac? This shares activity while open and uses local CPU power. No paid machines or remote commands.","compute_permission",["enabled":true])
            } else { updateNetwork("compute_permission",["enabled":false]) }
        }))
        if enabled { studyPanel }
        else { Text("Sharing works with compute off. Enable it on two approved Macs to split a study.").font(.caption).foregroundStyle(.secondary) }
    }

    @ViewBuilder private var studyPanel: some View {
        Picker("Study", selection:$massStudy) {
            Text("Sketch mass").tag(true)
            Text("Carrier benchmark").tag(false)
        }.pickerStyle(.segmented)
        if massStudy {
            Text("Rebuild this design at several values of a driving sketch dimension. The saved design stays unchanged.").font(.caption)
            HStack {
                TextField("Sketch ID",text:$feature)
                TextField("Dimension ID",text:$dimension)
                TextField("Values in mm",text:$sweep)
            }.textFieldStyle(.roundedBorder)
        } else {
            Text("Compare stock carrier designs using the standard load and power limits. This runs a separate benchmark.").font(.caption)
        }
        let job = live["job"] as? JSONObject ?? [:]
        let state = job["state"] as? String ?? "idle"
        if state != "idle" {
            Text((job["kind"] as? String ?? "Study") + " · " + state + " · " + String(job["completed"] as? Int ?? 0) + " of " + String(job["devices"] as? Int ?? 0) + " devices")
            if let count = job["evaluated"] as? Int {
                Text(String(count) + " alternatives evaluated")
                if let feasible=job["feasible"] as? Int { Text(String(feasible) + " pass all benchmark limits") }
                if let best=job["selected"] as? JSONObject, let ident=best["id"] as? String { Text("Selected " + ident).font(.caption.monospaced()) }
                let rows = job["rows"] as? [JSONObject] ?? []
                ForEach(rows.indices,id:\.self) { i in
                    let mm=rows[i]["mm"] as? Double ?? 0
                    let mass=(rows[i]["mass_g"] as? Double).map { String(format:"%.2f g",$0) } ?? "Invalid dimension"
                    Text(String(format:"%g mm  ·  ",mm) + mass).monospacedDigit()
                }
                if !rows.isEmpty { Text("Calculated mass only. Check fit and strength separately.").font(.caption) }
            }
        }
        if state=="waiting" { Button("Cancel study") { updateNetwork("compute_cancel") } }
        else { Button("Run distributed study") { startStudy() }.buttonStyle(.borderedProminent) }
    }

    private func startStudy() {
        var recipe: JSONObject = ["kind":"carrier.v1"]
        if massStudy {
            let pieces=sweep.components(separatedBy:",")
            let values=pieces.compactMap { Double($0.trimmingCharacters(in:.whitespaces)) }
            guard values.count == pieces.count, (2...24).contains(values.count), Set(values).count == values.count,
                  values.allSatisfy({ $0 > 0 && $0 <= 5000 }) else {
                failed=true; message="Enter 2 to 24 different positive values in mm, separated by commas."; return
            }
            let request:JSONObject=["feature":feature,"dimension":dimension,"values_mm":values]
            recipe=["kind":"sketch_mass.v1","sweep":request]
        }
        updateNetwork("compute_start",["recipe":recipe])
    }

    private func updateNetwork(_ action:String,_ extra:JSONObject = [:]) {
        guard busy.isEmpty, !repo.isEmpty else { return }
        var params:JSONObject=["action":action,"repo":repo,"confirm":true]
        params.merge(extra) { _,v in v }
        busy = action=="compute_start" ? "Rebuilding alternatives…" : "Updating project activity…"
        Task {
            defer { busy="" }
            do {
                live=try await ShareCommand.grotto(params)
                failed=false
                message=live["state"] as? String == "offline" ? "Compute disabled locally. GitHub is offline." : ""
            } catch { failed=true; message=error.localizedDescription }
        }
    }
}
