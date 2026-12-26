import SwiftUI
import UniformTypeIdentifiers
import WebKit
import CryptoKit

enum OutpacePalette {
  static let teal = Color(red: 0.25, green: 0.88, blue: 0.77)
  static let surface = Color(red: 0.045, green: 0.078, blue: 0.10)
}

struct PreparedPlate: Decodable {
  let filename, sha256, run, guide_id, total_time, bed: String
  let step: Int
  let grams: Double
  let warnings: [String]
  var url: URL { AppPaths.workspace.appendingPathComponent("desktop/print-plates").appendingPathComponent(filename) }

  func verify() throws {
    guard filename.range(of: #"^Outpace-Step-[0-9]+-[A-Za-z0-9_.-]+\.gcode\.3mf$"#, options:.regularExpression) != nil,
          url.resolvingSymlinksInPath() == AppPaths.workspace.resolvingSymlinksInPath()
            .appendingPathComponent("desktop/print-plates").appendingPathComponent(filename),
          let bytes = try? Data(contentsOf:url,options:.mappedIfSafe),
          SHA256.hash(data:bytes).map({String(format:"%02x",$0)}).joined() == sha256 else {
      throw ReviewError.invalid("The prepared file changed. Prepare this step again.")
    }
  }
}

/// One local user session, separate from the preview-only tools granted to the model.
actor GoalMCP {
  private var child: Process?
  private var reader: FileHandle?
  private var writer: FileHandle?
  private var buffer = Data()
  private var ticket = 0
  private var source: URL?
  private var granted = false

  func close() {
    try? writer?.close()
    try? reader?.close()
    if child?.isRunning == true { child?.terminate() }
    if granted { source?.stopAccessingSecurityScopedResource() }
    child = nil
    source = nil
    granted = false
    buffer.removeAll()
  }

  private func send(_ obj: JSONObject) throws {
    guard let writer else { throw ReviewError.invalid("Choose a STEP first.") }
    var bytes = try JSONSerialization.data(withJSONObject: obj)
    bytes.append(10)
    try writer.write(contentsOf: bytes)
  }

  private func rpc(_ method: String, _ params: JSONObject) throws -> JSONObject {
    guard let reader else { throw ReviewError.invalid("Start the review first.") }
    ticket += 1
    try send(["jsonrpc": "2.0", "method": method, "params": params, "id": ticket])
    while true {
      while let end = buffer.firstIndex(of: 10) {
        let line = buffer.prefix(upTo: end)
        buffer.removeSubrange(...end)
        guard let msg = try JSONSerialization.jsonObject(with: line) as? JSONObject else {
          continue
        }
        guard msg["id"] as? Int == ticket else { continue }
        if let result = msg["result"] as? JSONObject { return result }
        let detail = (msg["error"] as? JSONObject)?["message"] as? String
        throw ReviewError.invalid(detail ?? "MCP request failed.")
      }
      let chunk = reader.availableData
      guard !chunk.isEmpty, buffer.count < 64 * 1024 * 1024 else {
        throw ReviewError.invalid(
          "Review engine stopped. Check the STEP and installed engineering libraries.")
      }
      buffer.append(chunk)
    }
  }

  func connect(_ file: URL) throws -> URL {
    close()
    let folder = AppPaths.workspace.appendingPathComponent(
      "desktop/goal-reviews/" + UUID().uuidString)
    source = file
    granted = file.startAccessingSecurityScopedResource()
    try launch(["--goal-session", "--source", file.path, "--directory", folder.path])
    let list = try rpc("tools/list", [:])["tools"] as? [JSONObject] ?? []
    guard
      Set(list.compactMap { $0["name"] as? String })
        == Set(["review_step", "compare_paths", "revise_from_markup", "approve_design"])
    else {
      throw ReviewError.invalid("Unexpected review tools.")
    }
    return folder
  }

  private func launch(_ arguments: [String]) throws {
    guard let binary = Bundle.main.executableURL else {
      throw ReviewError.invalid("Missing app executable.")
    }
    let proc = Process()
    let input = Pipe()
    let output = Pipe()
    proc.executableURL = binary
    proc.arguments = arguments
    proc.environment = ChatDestination.clientEnvironment()
    proc.standardInput = input
    proc.standardOutput = output
    proc.standardError = FileHandle.standardError
    try proc.run()
    child = proc
    reader = output.fileHandleForReading
    writer = input.fileHandleForWriting
    _ = try rpc(
      "initialize",
      [
        "protocolVersion": "2025-06-18",
        "clientInfo": ["name": "Outpace Desktop", "version": "1.0"], "capabilities": JSONObject(),
      ])
    try send(["jsonrpc": "2.0", "method": "notifications/initialized"])
  }

  func checkSignIn(_ code:String) throws {
    defer { close() }
    try launch(["--mcp"])
    let result = try call("outpace_connect", ["code":code])
    guard result["connected"] as? Bool == true else { throw ReviewError.invalid("Check your Codex sign-in and retry.") }
  }

  func buildGuide(_ project: CADProjectKey, run: String) throws -> BuildGuideReport {
    defer { close() }
    try launch(["--mcp"])
    let result = try call("make_guide_read", ["request":[
      "project": project.project, "branch": project.branch, "run": run
    ]])
    return try JSONDecoder().decode(BuildGuideReport.self, from: JSONSerialization.data(withJSONObject:result))
  }

  func manufacture(_ project: CADProjectKey, run: String, choice: [String:String]) throws -> ManufacturingReceipt {
    defer { close() }
    try launch(["--mcp"])
    let result = try call("export_manufacturing_files", ["request":[
        "project":project.project, "branch":project.branch, "run":run, "choice":choice
    ] as JSONObject])
    let files = try JSONDecoder().decode(ManufacturingReceipt.self, from:JSONSerialization.data(withJSONObject:result))
    guard files.run == run, files.part == choice["part"], files.process == choice["process"], !files.files.isEmpty else {
        throw ReviewError.invalid("The selected part changed. Reopen Make.")
    }
    return files
  }

  func workshop() throws -> ShopInventory {
    defer { close() }
    try launch(["--mcp"])
    let value = try call("workshop_read",[:])
    return try JSONDecoder().decode(ShopInventory.self,from:JSONSerialization.data(withJSONObject:value))
  }

  func saveWorkshop(_ inventory:ShopInventory) throws {
    var saved=inventory
    saved.studio=nil
    let payload = try JSONSerialization.jsonObject(with:JSONEncoder().encode(saved))
    defer { close() }
    try launch(["--mcp"])
    _ = try call("workshop_save",["request":payload])
  }

  func layout(_ project:CADProjectKey, report:BuildGuideReport, machine:ShopMachine,
              copies:[String], export:Bool) throws -> PlateLayout {
    let row = try JSONSerialization.jsonObject(with:JSONEncoder().encode(machine))
    defer { close() }
    try launch(["--mcp"])
    let value = try call("prepare_make_layout",["request":[
        "project":project.project,"branch":project.branch,"run":report.run,"revision":report.revision,
        "machine":row,"occurrences":copies,"export":export
    ] as JSONObject])
    let result = try JSONDecoder().decode(PlateLayout.self,from:JSONSerialization.data(withJSONObject:value))
    guard result.run == report.run, result.parts.sorted() == copies.sorted(),
          result.area.width == machine.width, result.area.depth == machine.depth,
          !export || (result.receipt?.run == report.run && result.receipt?.revision == report.revision)
    else { throw ReviewError.invalid("The layout changed. Refresh Make.") }
    return result
  }

  func makePlate(_ project: CADProjectKey, report: BuildGuideReport, copies: [String]) throws -> MakePlateResult {
    guard let profile = report.printer_profile else { throw ReviewError.invalid("Refresh the printer settings.") }
    let preset = try JSONSerialization.jsonObject(with: JSONEncoder().encode(profile))
    defer { close() }
    try launch(["--mcp"])
    let result = try call("prepare_make_plate", ["request":[
      "project":project.project, "branch":project.branch, "run":report.run, "revision":report.revision,
      "profile":preset, "occurrences":copies
    ] as JSONObject])
    let data = try JSONSerialization.data(withJSONObject:result)
    let receipt = try JSONDecoder().decode(ManufacturingReceipt.self, from:data)
    let drawing = try JSONDecoder().decode(MakePlateResult.Drawing.self, from:data)
    guard receipt.run == report.run, receipt.revision == report.revision,
          receipt.plate?.parts.sorted() == copies.sorted(), receipt.plate?.printer == profile.printer,
          let file = receipt.printFile else { throw ReviewError.invalid("The plate changed. Refresh Make.") }
    _ = try receipt.checkedURL(file)
    return MakePlateResult(receipt:receipt, paths:drawing.paths)
  }

  func printStep(_ project: CADProjectKey, run: String, guideID: String, step: Int) throws -> PreparedPlate {
    defer { close() }
    try launch(["--mcp"])
    let result = try call("prepare_print_step", ["request":[
      "project":project.project, "branch":project.branch, "run":run, "step":step, "guide_id":guideID
    ]])
    let plate = try JSONDecoder().decode(PreparedPlate.self, from:JSONSerialization.data(withJSONObject:result))
    guard plate.run == run, plate.step == step, plate.guide_id == guideID else {
      throw ReviewError.invalid("The selected print step changed. Reload Make.")
    }
    try plate.verify()
    return plate
  }

  func chatProgress(_ project: CADProjectKey) throws -> ChatActivity? {
    defer { close() }
    try launch(["--mcp"])
    let result = try call("project_chat_progress", ["request": [
      "project": project.project, "branch": project.branch
    ]])
    guard let activity = result["activity"] else { return nil }
    return try JSONDecoder().decode(ChatActivity.self, from: JSONSerialization.data(withJSONObject: activity))
  }

  func attachReference(project:String, branch:String, name:String, bytes:Data, progress: (@Sendable (Double) -> Void)? = nil) throws -> JSONObject {
    defer { close() }
    try launch(["--mcp"])
    if bytes.count > 8 * 1024 * 1024 {
      let digest = SHA256.hash(data:bytes).map { String(format:"%02x",$0) }.joined()
      let ref:JSONObject = ["size":bytes.count,"sha256":digest,"format":"evidence"]
      var reply = try call("artifact_register",["request":ref])
      while let start = reply["next_offset"] as? Int {
        try Task.checkCancellation()
        guard start >= 0, start < bytes.count else { throw ReviewError.invalid("Check the reference upload size.") }
        progress?(Double(start)/Double(bytes.count))
        let end = min(start+46080,bytes.count)
        var chunk = ref
        chunk["offset"] = start
        chunk["data_base64"] = bytes.subdata(in:start..<end).base64EncodedString()
        reply = try call("artifact_register",["request":chunk])
        guard (reply["received"] as? Int ?? 0) >= end else { throw ReviewError.invalid("Retry the reference upload.") }
      }
      try Task.checkCancellation()
      progress?(1)
      return try call("workflow_attach_registered",["request":["project":project,"branch":branch,
          "filename":name,"size":bytes.count,"sha256":digest]])
    }
    return try call("workflow_attach",["request":["project":project, "branch":branch, "filename":name,
                                                    "content":bytes.base64EncodedString()]])
  }

  func routeExamples(study: GoalStudy, project: CADProjectKey) throws -> RouteExamples? {
    defer { close() }
    try launch(["--mcp"])
    let result = try call("viewer_goal_compare", ["request": [
      "handle": study.handle, "project": project.project, "branch": project.branch
    ]])
    guard result["run"] as? String == study.run,
          result["base"] as? String == study.base,
          let pair = result["route_examples"] as? JSONObject else { return nil }
    return try JSONDecoder().decode(RouteExamples.self, from: JSONSerialization.data(withJSONObject:pair))
  }

  /// A separate, short-lived client. Only the comparison document reaches the web view.
  func comparison(study: GoalStudy, project: CADProjectKey, simulate: Bool = false) throws -> JSONObject {
    defer { close() }
    try launch(["--mcp"])
    let result = try call("viewer_goal_compare", ["request": [
      "handle": study.handle, "project": project.project, "branch": project.branch
    ]])
    guard result["run"] as? String == study.run,
      result["base"] as? String == study.base, result["html"] is String
    else { throw ReviewError.invalid("The study no longer matches this revision.") }
    if simulate {
      guard let inputs = result["contact_request"] as? JSONObject else {
        throw ReviewError.invalid("Reopen the saved layouts to check which paths can be tested.")
      }
      return try call("viewer_path_compare", ["request":inputs])
    }
    return result
  }

  func approvedRun(_ key: CADProjectKey) throws -> String? {
    defer { close() }
    try launch(["--mcp"])
    let response = try call("assembly_candidates",["request":["project":key.project,"branch":key.branch]])
    return (response["approved"] as? JSONObject)?["run"] as? String
  }

  func candidate(_ tool: String, _ request: JSONObject) throws -> CandidateReview {
    defer { close() }
    try launch(["--mcp"])
    let result = try call(tool,["request":request])
    return try JSONDecoder().decode(CandidateReview.self,from:JSONSerialization.data(withJSONObject:result))
  }

  func checkAssembly(_ request: JSONObject) throws -> AssemblyReport {
    defer { close() }
    try launch(["--mcp"])
    let result = try call("assembly_compose_preview",["request":request])
    return try JSONDecoder().decode(AssemblyReport.self,from:JSONSerialization.data(withJSONObject:result))
  }

  func call(_ tool: String, _ arguments: JSONObject) throws -> JSONObject {
    let res = try rpc("tools/call", ["name": tool, "arguments": arguments])
    let text = (res["content"] as? [JSONObject])?.first?["text"] as? String
    guard res["isError"] as? Bool != true, let data = res["structuredContent"] as? JSONObject else {
      throw ReviewError.invalid(text ?? "No review result.")
    }
    return data
  }
}

struct StepInspection: NSViewRepresentable {
  let measures: DisplayUnits
  let saved: GoalBrief?
  let project: CADProjectKey
  let references: [String]
  let setBusy: (Bool) -> Void

  @MainActor final class Bridge: NSObject, WKScriptMessageHandlerWithReply {
    var lastUnits = DisplayUnits.metric
    var saved: GoalBrief?
    var project: CADProjectKey?
    var references: [String] = []
    var setBusy: ((Bool) -> Void)?
    #if OUTPACE_JOURNEY
      static var testHost: ((Bridge, WKWebView) -> Void)?
      var pick: (() -> URL?)?
    #endif
    let session = GoalMCP()
    private var pending = false
    private var folder: URL?
    private var file: URL?
    private var approved = false

    func makePage() -> WKWebView {
      let config = WKWebViewConfiguration()
      config.userContentController.addUserScript(lastUnits.bootstrap)
      if let icon = NSApplication.shared.applicationIconImage,
         let data = icon.tiffRepresentation, let bitmap = NSBitmapImageRep(data: data),
         let png = bitmap.representation(using: .png, properties: [:]) {
        let script = "document.getElementById('appLogo').src='data:image/png;base64,\(png.base64EncodedString())'"
        config.userContentController.addUserScript(WKUserScript(source: script, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
      }
      config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "goals")
      let page = WKWebView(frame: .zero, configuration: config)
      page.underPageBackgroundColor = NSColor(OutpacePalette.surface)
      page.appearance = NSAppearance(named: .darkAqua)
      let root = AppPaths.engine.appendingPathComponent("mccad/studio")
      #if OUTPACE_JOURNEY
        Self.testHost?(self, page)
      #endif
      page.loadFileURL(root.appendingPathComponent("goals.html"), allowingReadAccessTo: root)
      return page
    }
    func shutdown() {
      let client = session
      Task { await client.close() }
    }

    func userContentController(
      _ userContentController: WKUserContentController, didReceive message: WKScriptMessage,
      replyHandler: @escaping (Any?, String?) -> Void
    ) {
      guard message.frameInfo.isMainFrame,
        message.frameInfo.request.url?.standardizedFileURL.path
          == AppPaths.engine.appendingPathComponent("mccad/studio/goals.html").standardizedFileURL
          .path,
        let body = message.body as? JSONObject, let name = body["name"] as? String,
        let args = body["args"] as? JSONObject, !pending
      else {
        replyHandler(nil, "Cannot start this request.")
        return
      }
      pending = true
      setBusy?(true)
      Task { @MainActor in
        defer { pending = false; setBusy?(false) }
        do { replyHandler(try await perform(name, args), nil) } catch {
          replyHandler(nil, error.localizedDescription)
        }
      }
    }

    private func perform(_ name: String, _ args: JSONObject) async throws -> JSONObject {
      switch name {
      case "initial":
        var initial = saved?.packet ?? [:]
        initial["references"] = references
        return initial
      case "attach":
        guard let project else { throw ReviewError.invalid("Open a project first.") }
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.pdf, .plainText, .png, .jpeg]
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let file=panel.url else { return [:] }
        let start = file.startAccessingSecurityScopedResource()
        defer { if start {file.stopAccessingSecurityScopedResource()} }
        guard let size=try file.resourceValues(forKeys:[.fileSizeKey]).fileSize, size <= DocumentOCR.maxReferenceBytes else {
          throw ReviewError.invalid("Choose a reference up to 64 MiB.")
        }
        let name = file.lastPathComponent
        _ = try await GoalMCP().attachReference(project:project.project,branch:project.branch,
                                                name:name,bytes:Data(contentsOf:file))
        references.append(name)
        return ["filename":name]
      case "choose":
        let chosen: URL?
        func selectFile() -> URL? {
          let panel = NSOpenPanel()
          panel.allowedContentTypes = ["step", "stp"].compactMap { UTType(filenameExtension: $0) }
          panel.allowsMultipleSelection = false
          return panel.runModal() == .OK ? panel.url : nil
        }
        #if OUTPACE_JOURNEY
          chosen = pick == nil ? selectFile() : pick?()
        #else
          chosen = selectFile()
        #endif
        if let chosen {
          file = chosen
          return ["file": chosen.lastPathComponent]
        }
        return [:]
      case "reviews":
        let root = AppPaths.workspace.appendingPathComponent("desktop/goal-reviews")
        try FileManager.default.createDirectory(
          at: root, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        NSWorkspace.shared.open(root)
        return [:]
      case "reveal":
        guard approved, let folder else {
          throw ReviewError.invalid("Approve a design copy first.")
        }
        NSWorkspace.shared.activateFileViewerSelecting([
          folder.appendingPathComponent("Approved/approved.step")
        ])
        return [:]
      case "review_step":
        guard let packet = args["goals"],
          let data = try? JSONSerialization.data(withJSONObject: packet),
          let goals = try? JSONDecoder().decode(GoalBrief.self, from: data), goals.valid
        else {
          throw ReviewError.invalid(
            "Enter the inspection goal and at least one objective.")
        }
        saved = goals
        guard let file else { throw ReviewError.invalid("Select a STEP to inspect.") }
        approved = false
        folder = try await session.connect(file)
      case "compare_paths", "revise_from_markup", "approve_design": break
      default: throw ReviewError.invalid("Unknown review command.")
      }
      let answer = try await session.call(name, args)
      if name == "approve_design" { approved = answer["approved"] != nil }
      return answer
    }
  }

  func makeCoordinator() -> Bridge { Bridge() }
  func makeNSView(context: Context) -> WKWebView {
    let b = context.coordinator
    b.lastUnits = measures
    b.project = project
    b.references = references
    b.saved = saved
    b.setBusy = setBusy
    return b.makePage()
  }
  func updateNSView(_ page: WKWebView, context: Context) {
    if context.coordinator.lastUnits != measures {
      context.coordinator.lastUnits = measures
      measures.apply(to: page)
    }
    context.coordinator.setBusy = setBusy
  }
  static func dismantleNSView(_ page: WKWebView, coordinator: Bridge) {
    page.configuration.userContentController.removeScriptMessageHandler(
      forName: "goals", contentWorld: .page)
    coordinator.shutdown()
  }
}
