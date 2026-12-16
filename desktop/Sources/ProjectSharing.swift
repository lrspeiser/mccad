import SwiftUI

enum ShareCommand {
    static func call(_ operation: JSONObject) async throws -> JSONObject {
        let data = try await DesktopWorkflowCommand.run(["action":"sharing","sharing":operation])
        guard let result = try JSONSerialization.jsonObject(with: data) as? JSONObject else {
            throw ReviewError.invalid("Outpace did not receive a sharing result.")
        }
        return result
    }

    // Inspect only the local bindings. Never start a network task for an unshared design.
    static func automatic(_ key: CADProjectKey) -> String? {
        let folder = AppPaths.workspace.appendingPathComponent("sharing")
        let files = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        for file in files ?? [] where file.pathExtension == "json" {
            guard let data = try? Data(contentsOf:file),
                  let entry = try? JSONSerialization.jsonObject(with:data) as? JSONObject,
                  entry["project"] as? String == key.project, entry["branch"] as? String == key.branch,
                  entry["state"] as? String == "synced", entry["auto_sync"] as? Bool == true else { continue }
            return entry["repo"] as? String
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
    @State private var joining = false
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
                Button("Done") { dismiss() }.keyboardShortcut(.cancelAction)
            }
            Picker("Sharing", selection:$joining) {
                Text("This design").tag(false)
                Text("Join a project").tag(true)
            }.labelsHidden().pickerStyle(.segmented).disabled(!busy.isEmpty)
                .onChange(of: joining) { _,_ in selectProject() }
            ScrollView {
                VStack(alignment:.leading,spacing:14) {
                    if joining { joinPanel }
                    else {
                        Text(title).font(.headline)
                        if repo.isEmpty { createPanel }
                    }
                    if !repo.isEmpty { projectPanel }
                    Divider()
                    Text("Sign in with GitHub CLI on this Mac using gh auth login. Install Grotto on both Macs for direct WireGuard transfers. Sharing never grants access to run jobs on your Mac.")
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
            .task { perform("list") }
            .alert(confirmation,isPresented:Binding(get:{ !confirmation.isEmpty },set:{ if !$0 { confirmation="" } })) {
                Button("Cancel",role:.cancel) {}
                Button("Confirm") {
                    guard let action = pending.removeValue(forKey:"action") as? String else { return }
                    perform(action,pending)
                }
            }
    }

    @ViewBuilder private var createPanel: some View {
        if let revision, key.branch == "main" {
            Text("Create a private GitHub repository for the saved design, its revision history and brief notes. Approved Macs can edit it. Chat and settings stay on this Mac.")
            Toggle("Include brief attachments, including future uploads",isOn:$include)
            Text("This shares the original documents. Removing access later cannot recall copies already downloaded.").font(.caption).foregroundStyle(.secondary)
            Button("Create private project") {
                perform("create",["project":key.project,"branch":key.branch,"revision":revision,"include_attachments":include])
            }.buttonStyle(.borderedProminent)
        } else {
            Text("Open a saved native design on its main branch to share it. Use Join a project to receive a teammate’s design.")
        }
        Button("Check GitHub sign-in") { perform("identity") }
    }

    @ViewBuilder private var joinPanel: some View {
        HStack {
            TextField("owner/outpace-…",text:$target).textFieldStyle(.roundedBorder)
            Button("Request access") {
                perform("join",["repo":target.trimmingCharacters(in:.whitespacesAndNewlines)])
            }.disabled(target.isEmpty)
            Button("Check invitations") { perform("inbox") }
        }
        Text("For a second Mac signed into the same GitHub account, paste the repository name above. Compare fingerprints on both Macs before approval.").font(.callout).foregroundStyle(.secondary)
        ForEach(invites.indices,id:\.self) { idx in
            let item = invites[idx]
            if let name = item["repo"] as? String, let invitation = item["invitation"] as? Int {
                Button("Accept \(name)") {
                    ask("Accept this GitHub invitation and register this Mac with \(name)?","join",["repo":name,"invitation":invitation])
                }
            }
        }
        ForEach(saved.indices,id:\.self) { idx in
            if let name = saved[idx]["repo"] as? String {
                Button(name) { select(name) }.buttonStyle(.link)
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
                Text("Automatic sync offers published edits over Grotto. To transfer manually, sync here, start an offer, then click Sync now on the other Mac within 90 seconds. Both Macs need GitHub access.").font(.callout).foregroundStyle(.secondary)
            }
            if let conflict = details["conflict"] as? JSONObject, let branch = conflict["branch"] as? String, let rev = details["revision"] as? String {
                Text("Edits on both Macs. Review \(branch) in Files. Both versions will be retained.").foregroundStyle(.orange)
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
            if !approved && (match?["auto_sync"] as? Bool == true) {
                Button("Pause automatic sync") { perform("automatic",["enabled":false]) }
            }
            Button("Disconnect this Mac…") { ask("Remove this local link? The design, device key and GitHub copy remain.","disconnect",[:]) }
        }
    }

    @ViewBuilder private var accessPanel: some View {
        Divider()
        Text("Access").font(.headline)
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
        repo=name
        details=[:]
        profile=[:]
        message=""
        failed=false
        if !repo.isEmpty { perform("status") }
    }
    private func selectProject() {
        let active = saved.first { $0["project"] as? String == key.project && $0["branch"] as? String == key.branch }
        select(joining || revision == nil ? "" : active?["repo"] as? String ?? "")
    }
    private func perform(_ action:String, _ extra:JSONObject = [:]) {
        guard busy.isEmpty else { return }
        var params:JSONObject = ["action":action,"confirm":true,"render":true]
        if !repo.isEmpty { params["repo"]=repo }
        params.merge(extra) { _,v in v }
        failed=false
        busy = action=="offer" ? "Offering for 90 seconds. Click Sync now on the other Mac…" : "Working with \(action == "list" ? "local projects" : "GitHub")…"
        Task {
            defer { if action != "list" { busy="" } }
            do {
                let output = try await ShareCommand.call(params)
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
                    repo=(output["repo"] ?? params["repo"]) as? String ?? ""
                    invites=[]
                }
                if action=="disconnect" { repo=""; details=[:] }
                let captions = ["linked":"Already linked. Use Sync now to exchange edits.","pending":"Awaiting approval","published":"Published to GitHub","conflict":"Both versions saved. Resolve the conflict before syncing again.","received":"Received design","delivered":"Transfer verified","expired":"Offer expired without a verified receipt","current":"Already up to date","invited":"GitHub invitation sent","approved":"Device approved","revoked":"Access revoked","disconnected":"This Mac is disconnected","automatic":"Automatic sync enabled","manual":"Automatic sync paused","already_member":"Already a member"]
                message = output["message"] as? String ?? captions[status] ?? (action=="inbox" ? "\(invites.count) invitations" : "")
                if let via=output["transport"] as? String, via != "none" { message += " · " + (via=="github" ? "GitHub" : "Grotto WireGuard") }
                if let error=output["render_error"] as? String { failed=true; message += " · " + error }
                if let run=output["run"] as? String, ["received","current"].contains(status) { received(run) }
                if !["identity","lookup","inbox","status","offer"].contains(action) {
                    let links=try await ShareCommand.call(["action":"list"])
                    saved=links["projects"] as? [JSONObject] ?? []
                    if !repo.isEmpty && status != "offline" {
                        details=try await ShareCommand.call(["action":"status","repo":repo])
                    }
                }
            } catch { busy=""; failed=true; message=error.localizedDescription }
        }
    }
}
