import AppKit
import SwiftUI
import WebKit

// The test host uses the production WebKit page, Swift bridge and packaged MCP processes.
// File selection and synthetic pointer events are confined to this test executable.
@main @MainActor final class GoalJourney: NSObject, WKScriptMessageHandlerWithReply {
  static var instance: GoalJourney?
  static func main() {
    guard CommandLine.arguments.dropFirst().first == "--test-goal-journey" else {
      Main.main()
      return
    }
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.prohibited)
    instance = GoalJourney()
    Task {
      do {
        try await instance!.run()
        exit(0)
      } catch {
        fputs("Journey failed: \(error)\n", stderr)
        exit(1)
      }
    }
    NSApp.run()
  }
  let folder = URL(fileURLWithPath: CommandLine.arguments[2])
  let file = URL(fileURLWithPath: CommandLine.arguments[3])
  let workspace = OutpaceWorkspace()
  let chat = CADChatState()
  let window = NSWindow(
    contentRect: NSRect(x: -4400, y: -3800, width: 1440, height: 822), styleMask: .borderless,
    backing: .buffered, defer: false)
  var page: WKWebView!
  var shots = [JSONObject]()
  func snap(_ data: JSONObject) async throws {
    try await Task.sleep(nanoseconds: 32_000_000)
    let config = WKSnapshotConfiguration()
    config.snapshotWidth = 900
    let image = try await page.takeSnapshot(configuration: config)
    guard let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
      throw CocoaError(.fileWriteUnknown)
    }
    let picture = NSBitmapImageRep(cgImage: cg)
    let name = String(format: "frame%04d.png", shots.count)
    try picture.representation(using: .png, properties: [:])!.write(
      to: folder.appendingPathComponent(name))
    var event = data
    event["frame"] = name
    shots.append(event)
    try JSONSerialization.data(withJSONObject: shots).write(
      to: folder.appendingPathComponent("timeline.json"), options: .atomic)
    if let phase = data["key"] as? String, !phase.isEmpty {
      print(name, phase, data["height"] ?? "")
      fflush(stdout)
    }
  }
  func userContentController(
    _ userContentController: WKUserContentController, didReceive message: WKScriptMessage,
    replyHandler: @escaping (Any?, String?) -> Void
  ) {
    Task { @MainActor in
      do {
        try await snap(message.body as! JSONObject)
        replyHandler(true, nil)
      } catch { replyHandler(nil, error.localizedDescription) }
    }
  }
  func run() async throws {
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    StepInspection.Bridge.testHost = { [weak self] bridge, view in
      guard let self else { return }
      bridge.pick = { [weak self] in self?.file }
      self.page = view
      view.configuration.userContentController.addScriptMessageHandler(
        self, contentWorld: .page, name: "capture")
    }
    let host = NSHostingView(
      rootView: ReviewWindow(chat: chat, workspace: workspace)
        .preferredColorScheme(.dark).tint(OutpacePalette.teal).accentColor(OutpacePalette.teal))
    window.appearance = NSAppearance(named: .darkAqua)
    window.setContentSize(NSSize(width: 1700, height: 890))
    window.contentView = host
    window.orderBack(nil)
    try await Task.sleep(nanoseconds: 700_000_000)
    let last = chat.history.key
    workspace.newFile += 1
    for _ in 0..<40 where chat.history.key == last { try await Task.sleep(nanoseconds:100_000_000) }
    try await Task.sleep(nanoseconds:300_000_000)
    workspace.inspectingSTEP = true
    for _ in 0..<180 {
      try await Task.sleep(nanoseconds: 100_000_000)
      if chat.history.key != last, let page,
        (try? await page.evaluateJavaScript("document.body?.dataset.ready")) as? String == "yes"
      {
        break
      }
    }
    guard chat.history.key != last, let page else {
      throw ReviewError.invalid("STEP inspection did not open.")
    }
    guard let sheet = page.window else { throw ReviewError.invalid("Missing STEP sheet.") }
    let size = sheet.contentView!.bounds.size
    sheet.setContentSize(
      NSSize(
        width: size.width + 1440 - page.bounds.width, height: size.height + 822 - page.bounds.height
      ))
    try await Task.sleep(nanoseconds: 500_000_000)
    print("New Project", page.bounds.size, "STEP inspection")
    do {
      let script = try String(contentsOfFile: CommandLine.arguments[4], encoding: .utf8)
      let value = try await page.callAsyncJavaScript(
        script, arguments: [:], in: nil, contentWorld: .page)
      guard chat.history.goalBrief == nil else { throw ReviewError.invalid("Inspection replaced project goals.") }
      print("Completed", value ?? "", shots.count)
    } catch {
      try? await snap(["key": "failure"])
      print(
        "Visible state:",
        (try? await page.evaluateJavaScript("document.body.innerText.slice(-600)")) ?? "")
      print("Error info:", (error as NSError).userInfo)
      throw error
    }
    StepInspection.Bridge.testHost = nil
  }
}
