import AppKit
import SwiftUI
import WebKit

private struct KitBotPage: NSViewRepresentable {
    let url: URL
    func makeNSView(context: Context) -> WKWebView {
        let view = WKWebView()
        view.loadFileURL(url, allowingReadAccessTo: url)
        return view
    }
    func updateNSView(_ view: WKWebView, context: Context) {}
}

struct KitBotLab: View {
    @State private var folder = AppPaths.workspace.appendingPathComponent("KitBot/\(UUID().uuidString)")
    @State private var page: UUID?
    @State private var job: Process?
    @State private var status = "Preparing comparison…"
    @State private var recording = false
    @State private var vendor = "claude"
    @State private var model = "claude-opus-5-5"
    @State private var trial = "battery"
    @State private var answer = ""
    @State private var start: ContinuousClock.Instant?
    @State private var elapsed: Double?
    private var index: URL { folder.appendingPathComponent("index.html") }

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Menu("New run") {
                    Button("Replay included results") { fresh([]) }
                    Divider()
                    Button("GPT via Codex") { fresh(["--live","gpt"]) }
                    Button("Opus 5.5 via Claude Code") { fresh(["--live","claude"]) }
                    Button("Both signed-in CLIs") { fresh(["--live","both"]) }
                    Divider()
                    Button("Import FIRST STEP and inventory") { fresh(["--import-first"]) }
                    Button("Recheck with installed Team 2046 CAD") { fresh(["--measure"]) }
                }.fixedSize().help("Live runs send only the published measurement prompts and consume account usage.")
                Button("Time a web answer…") { recording = true }.disabled(page == nil)
                Button("Export STEP") { launch(["--step"]) }.disabled(page == nil)
                Button("Save movie") { launch(["--movie"]) }.disabled(page == nil)
                Button("Show files") { NSWorkspace.shared.open(folder) }.disabled(page == nil)
                Spacer()
                if job != nil { ProgressView().controlSize(.small) }
                Text(status).font(.caption).lineLimit(2).textSelection(.enabled).help(status)
            }.padding(10).disabled(job != nil)
            Divider()
            if let current = page {
                KitBotPage(url: index).id(current)
            } else {
                Spacer()
                Text(status).textSelection(.enabled)
                Spacer()
            }
        }
        .frame(minWidth: 920, minHeight: 690)
        .onAppear { if page == nil && job == nil { launch([]) } }
        .sheet(isPresented: $recording) { manual }
    }

    private var manual: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Record a browser run").font(.title2.bold())
            Text("Start with a fresh chat. Copy the brief, paste it into your chosen model and start the clock at Send. Stop it at the complete answer. This timing is marked manual.")
            HStack {
                Picker("Lane", selection: $vendor) {
                    Text("Claude").tag("claude")
                    Text("GPT").tag("gpt")
                }.onChange(of: vendor) { _, v in model = v == "claude" ? "claude-opus-5-5" : "gpt-6.3-astra" }
                Picker("Task", selection: $trial) {
                    ForEach(["intake","battery","drive"], id: \.self) { Text($0.capitalized) }
                }
                TextField("Exact model",text: $model)
            }.disabled(start != nil)
            HStack {
                Button("Copy brief") {
                    if let prompt = try? String(contentsOf: folder.appendingPathComponent(trial + ".txt"), encoding: .utf8) {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(prompt, forType: .string)
                    }
                }
                Button("Start") { start = .now; elapsed = nil }
                Button("Stop") {
                    if let t = start {
                        let d = t.duration(to: .now).components
                        elapsed = Double(d.seconds) + Double(d.attoseconds) / 1e18
                    }
                }.disabled(start == nil || elapsed != nil)
                if let s = elapsed { Text(String(format:"%.2f s",s)) }
                else if start != nil { Text("Timing…") }
            }
            Text("Paste the complete JSON response")
            TextEditor(text: $answer).font(.system(.body,design:.monospaced)).frame(height:140)
            let exists = FileManager.default.fileExists(atPath:folder.appendingPathComponent(vendor+"-"+trial+".json").path)
            if exists { Text("A result is already saved. Start a new replay to record another attempt.") }
            HStack {
                Spacer()
                Button("Cancel") { closeManual() }
                Button("Score in Outpace") {
                    guard let t = elapsed else { return }
                    launch(["--record",vendor,"--case",trial,"--model",model,"--seconds",String(t)],input:answer)
                    closeManual()
                }.disabled(exists || elapsed == nil || model.isEmpty || answer.isEmpty || answer.utf8.count > 20000)
            }
        }.padding(22).frame(width:600).interactiveDismissDisabled()
    }

    private func closeManual() { recording = false; start = nil; elapsed = nil; answer = "" }

    private func fresh(_ args: [String]) {
        folder = AppPaths.workspace.appendingPathComponent("KitBot/\(UUID().uuidString)")
        page = nil
        launch(args)
    }

    private func launch(_ args: [String], input: String = "") {
        let task = Process(), log = Pipe(), source = Pipe()
        task.executableURL = Bundle.main.executableURL
        task.arguments = args.contains("--movie") ? ["--kitbot-movie",folder.path] : ["--kitbot","--out",folder.path,"--sample"] + args
        task.standardOutput = log
        task.standardError = log
        task.standardInput = source
        status = args.contains("--live") ? "Running fresh trials. Signed-in accounts only…" : "Running Outpace…"
        job = task
        do {
            try task.run()
            DispatchQueue.global().async {
                try? source.fileHandleForWriting.write(contentsOf: Data(input.utf8))
                try? source.fileHandleForWriting.close()
                let data = log.fileHandleForReading.readDataToEndOfFile()
                task.waitUntilExit()
                DispatchQueue.main.async {
                    job = nil
                    if FileManager.default.fileExists(atPath:index.path) { page = UUID() }
                    if task.terminationStatus != 0 {
                        status = String(decoding:data.suffix(300),as:UTF8.self)
                    } else if args.contains("--movie") {
                        status = "Saved a 24-second replay."
                        NSWorkspace.shared.open(folder)
                    } else if args.contains("--step") {
                        status = "STEP checked. See files for concepts and evidence."
                        NSWorkspace.shared.open(folder)
                    } else { status = "Recorded lanes are marked. Live runs use account quota." }
                }
            }
        } catch { job = nil; status = error.localizedDescription }
    }
}
