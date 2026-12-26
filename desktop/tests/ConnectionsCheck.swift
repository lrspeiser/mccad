// Exercise the native workflow with an isolated workspace, without opening a window on screen.
import AppKit
import SwiftUI

@main @MainActor enum ConnectionsCheck {
    static func main() {
        guard CommandLine.arguments.dropFirst().first == "--test-connections" else {Main.main();return}
        precondition(ProcessInfo.processInfo.environment["MCCAD_OUT"] != nil)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        Task {
            do { try await exercise(); print("Connection view, grant, isolation and disconnect passed.");exit(0) }
            catch { print("Connection check failed",error);exit(1) }
        }
        NSApp.run()
    }

    static func exercise() async throws {
        let dest=URL(fileURLWithPath:CommandLine.arguments[2],isDirectory:true)
        let file=dest.appendingPathComponent("Reference.md")
        try "Test fixture".write(to:file,atomically:true,encoding:.utf8)
        let key=CADProjectKey(project:"example")
        let other=CADProjectKey(project:"example",branch:"other")
        let result=try await ProjectConnections.run("connect",for:key,args:["provider":"Local folder"],file:file)
        precondition(result.sources.count==1 && result.connected?.label=="Reference.md")
        let another=try await ProjectConnections.run("list",for:other)
        precondition(another.sources.isEmpty)
        let window=NSWindow(contentRect:NSRect(x:-4000,y:-4000,width:670,height:596),styleMask:[.borderless],backing:.buffered,defer:false)
        window.appearance=NSAppearance(named:.darkAqua)
        for setup in [true,false] {
            let view=NSHostingView(rootView: ProjectSourcesView(key:key,name:"Bench fixture",setup:setup,close:{},
                useInChat:setup ? nil : {},url:setup ? "" : "https://github.com/example/fixture/tree/main/cad"))
            window.contentView=view
            window.orderBack(nil)
            try await Task.sleep(nanoseconds:2_500_000_000)
            view.layoutSubtreeIfNeeded()
            guard let bitmap=view.bitmapImageRepForCachingDisplay(in:view.bounds) else { throw CocoaError(.fileWriteUnknown) }
            view.cacheDisplay(in:view.bounds,to:bitmap)
            let target=dest.appendingPathComponent(setup ? "setup.png":"link.png")
            try bitmap.representation(using:.png,properties:[:])!.write(to:target)
        }
        let disconnected=try await ProjectConnections.run("disconnect",for:key,args:["source":result.sources[0].id])
        precondition(disconnected.sources.isEmpty && FileManager.default.fileExists(atPath:file.path))
    }
}
