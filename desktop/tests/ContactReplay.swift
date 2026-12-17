// Record the actual HTML replay exported by path_compare_mcp.py.
// Run against a trusted local Outpace export. No design or solver access.
import AppKit
import WebKit

@main @MainActor enum ContactReplay {
    static func main() async throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let args = CommandLine.arguments
        guard args.count == 2 else { throw CocoaError(.fileReadInvalidFileName) }
        let folder = URL(fileURLWithPath: args[1], isDirectory: true)
        let frames = folder.appendingPathComponent("frames", isDirectory: true)
        let source = try String(contentsOf: folder.appendingPathComponent("replay.html"), encoding: .utf8)
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1080, height: 1280), configuration: config)
        web.loadHTMLString(source, baseURL: nil)
        for _ in 0..<100 {
            try await Task.sleep(nanoseconds: 100_000_000)
            if try await web.evaluateJavaScript("typeof window.seek === 'function'") as? Bool == true { break }
        }
        let options = WKSnapshotConfiguration()
        var maxHeight = 0
        let modes = ["spread", "burst", "packed"]
        for mode in modes {
            let js = "window.seek(0,'\(mode)'); Math.ceil(document.querySelector('footer').getBoundingClientRect().bottom/2)*2+4"
            guard let height = try await web.evaluateJavaScript(js) as? Int, height <= 1280 else {
                throw CocoaError(.fileReadCorruptFile)
            }
            maxHeight = max(height, maxHeight)
        }
        try FileManager.default.createDirectory(at: frames, withIntermediateDirectories: false)
        options.rect = CGRect(x: 0, y: 0, width: 1080, height: maxHeight)
        for (chapter, mode) in modes.enumerated() {
            // At 15 output frames per second this matches the player's half-speed setting.
            for frame in 0...120 {
                let js = "window.seek(\(Double(frame) / 30),'\(mode)'); true"
                _ = try await web.evaluateJavaScript(js)
                let image = try await web.takeSnapshot(configuration: options)
                guard let tiff = image.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff),
                      let data = bitmap.representation(using: .png, properties: [:]) else {
                    throw CocoaError(.fileWriteUnknown)
                }
                let name = String(format: "%04d.png", chapter * 121 + frame)
                try data.write(to: frames.appendingPathComponent(name))
                if mode == "packed" && frame == 44 {
                    try data.write(to: folder.appendingPathComponent("comparison.png"))
                }
            }
        }
    }
}
