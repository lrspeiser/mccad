import AppKit
import Sparkle
import SwiftUI

/// Test-only host with an ephemeral bundle ID. Never downloads or installs a release.
@main @MainActor struct UpdateProbe {
  static func main() {
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.accessory)
    let args = CommandLine.arguments
    let win = NSWindow(
      contentRect: NSRect(x: 1, y: 1, width: 300, height: 55),
      styleMask: [.titled], backing: .buffered, defer: false)
    let badge = NSHostingView(rootView: OutpaceIdentity())
    win.contentView = badge
    win.orderBack(nil)
    let updates = AppUpdates.shared
    let expected = args[1] == "new" ? "1.1 (47)" : nil
    precondition(updates.availableVersion == nil && OutpaceIdentity.version == "1.0 (46)")
    Task {
      try? await Task.sleep(nanoseconds: 300_000_000)
      let updater = updates.controller.updater
      updater.checkForUpdateInformation()
      for _ in 0..<100 {
        try? await Task.sleep(nanoseconds: 100_000_000)
        if !updater.sessionInProgress { break }
      }
      guard !updater.sessionInProgress, updates.availableVersion == expected,
        updates.canCheck
      else { exit(1) }
      let width = badge.fittingSize.width
      print(args[1], OutpaceIdentity.version, updates.availableVersion ?? "no update")
      if expected != nil {
        updates.check()
        guard updater.sessionInProgress else { exit(1) }
      }
      try String(describing: width).write(toFile: args[2], atomically: true, encoding: .utf8)
      exit(0)
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 15) { exit(2) }
    NSApp.run()
  }
}
