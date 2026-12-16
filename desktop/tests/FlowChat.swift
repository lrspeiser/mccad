// Test-only entry point. Compile with desktop/verify-flow-chat.sh.
import AppKit
import SwiftUI

@main @MainActor final class GoalCheck {
  static var instance: GoalCheck?
  static func main() {
    guard CommandLine.arguments.dropFirst().first == "--verify-goal" else {
      Main.main()
      return
    }
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.accessory)
    instance = GoalCheck()
    Task {
      do {
        try await instance!.test()
        print("PASS")
        exit(0)
      } catch {
        fputs("FAIL \(error)\n", stderr)
        exit(1)
      }
    }
    NSApp.run()
  }
  let chat = CADChatState()
  #if OUTPACE_STUDIO
    let workspace = OutpaceWorkspace()
  #endif
  let window = NSWindow(
    contentRect: NSRect(x: 0, y: 15, width: 1360, height: 865),
    styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
  let dest = URL(fileURLWithPath: CommandLine.arguments[2])
  func check(_ ok: Bool, _ label: String) throws {
    if !ok { throw NSError(domain: label, code: 1) }
    print(label)
    fflush(stdout)
  }
  func snap(_ view: NSView, _ name: String) throws {
    view.layoutSubtreeIfNeeded()
    let rect = view.bounds
    guard let rep = view.bitmapImageRepForCachingDisplay(in: rect) else { return }
    view.cacheDisplay(in: rect, to: rep)
    try rep.representation(using: .png, properties: [:])?.write(
      to: dest.appendingPathComponent(name + ".png"))
  }
  func wait() async throws { try await Task.sleep(nanoseconds: 350_000_000) }
  func test() async throws {
    #if OUTPACE_STUDIO
      workspace.page = .design
      window.contentView = NSHostingView(rootView: ReviewWindow(chat: chat, workspace: workspace))
    #else
      window.contentView = NSHostingView(rootView: ReviewWindow(chat: chat))
    #endif
    window.title = "Outpace"
    window.orderBack(nil)
    chat.newChat()
    let project = chat.history.key
    try await wait()
    for i in [1, 2] {
      chat.draft =
        i == 1
        ? "Design an FRC robot that can process the most balls per second possible."
        : "Use full match cycles. Collect for 6 seconds, travel for 2 seconds and unload in 3 seconds. Keep the same hardware choices and rerun the comparison."
      chat.send(provider: .codex, model: "", viewing: nil)
      try check(chat.running, "Chat submitted \(i)")
      var last = ""
      for _ in 0..<1400 {
        if !chat.running { break }
        if let s = chat.status, s != last {
          last = s
          print(s)
          fflush(stdout)
        }
        try await wait()
      }
      try check(!chat.running && chat.error == nil, chat.error ?? "Chat finished \(i)")
      try await wait()
      try snap(window.contentView!, "chat\(i)")
      try check(chat.history.flowStudies?.count == i, "Persisted study \(i)")
      let all = chat.history.flowStudies!
      let current = all.last!
      try check(current.checkpoint != nil, "STEP checkpoint \(i)")
      if current.summary.finalists.count > 1 {
        let comparison = try await GoalMCP().comparison(study:current, project:project)
        try check(comparison.contains("Compare layouts") && !comparison.contains(current.handle),
                  "Standalone comparison for the current study")
      }
      if let step = current.checkpoint {
        let path = AppPaths.workspace.appendingPathComponent("v2").appendingPathComponent(step.id)
        guard let item = ReviewItem.load(folder: path, sample: false) else {
          throw CocoaError(.fileReadCorruptFile)
        }
        let scene = try ReviewScene(data: item.checkedFile(item.viewer))
        try check(
          scene.names.count == step.solids && step.interference_count == 0,
          "Native scene matches checked layout")
      }
      let sheet = NSHostingView(
        rootView: GoalStudyReview(
          studies: all, selected: current, base: nil, open: { _ in }, ask: { _ in }))
      let dialog = NSWindow(
        contentRect: NSRect(x: 0, y: 10, width: 700, height: 620), styleMask: [.titled],
        backing: .buffered, defer: false)
      dialog.contentView = sheet
      dialog.orderBack(nil)
      try await wait()
      try snap(sheet, "review\(i)")
      dialog.orderOut(nil)
      if i == 2 {
        try check(
          current.summary.revision != nil && current.summary.mission.deliver_s == 3
            && current.summary.mode == "cycle", "Reconsidered stored choices")
      }
      chat.newChat()
      try check(chat.history.flowStudies == nil, "Isolated other project")
      chat.openProject(project)
      try check(chat.history.flowStudies?.last?.handle == current.handle, "Reopened original study")
      try await wait()
    }
    let restored = CADChatState()
    try check(restored.history.flowStudies?.count == 2, "Persisted both studies on relaunch")
  }
}
