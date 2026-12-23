// Build with the desktop sources using test-provider-setup.sh. Child processes
// delegate to the real signed bundle, including the outpace_connect MCP check.
import AppKit
import SwiftUI

@main @MainActor enum ProviderSetupTest {
    static func main() {
        let env = ProcessInfo.processInfo.environment
        guard let app = env["OUTPACE_TEST_EXECUTABLE"], env["MCCAD_OUT"] != nil else { exit(2) }
        guard CommandLine.arguments.dropFirst().first == "--setup-test" else {
            let args = ([app] + CommandLine.arguments.dropFirst()).map { strdup($0) } + [nil]
            args.withUnsafeBufferPointer { _ = execv(app,$0.baseAddress!) }
            exit(2)
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        Task {
            do { try await run() }
            catch { print("Failed", error); exit(1) }
        }
        NSApp.run()
    }

    static func run() async throws {
        let args = CommandLine.arguments
        let provider = ChatDestination(rawValue:args[2])!
        let verify = args[3] == "verify"
        guard !ChatDestination.returning else { exit(3) }
        let state = FirstRunConnection()
        var started:ChatDestination?
        let root = FirstRunScreen(connected:{ started = $0 },setup:state)
            .environment(\.colorScheme,.dark)
        let window = NSWindow(contentRect:NSRect(x:-4000,y:0,width:920,height:770),
                              styleMask:[.borderless],backing:.buffered,defer:false)
        let view = NSHostingView(rootView:root)
        window.contentView = view
        window.orderFrontRegardless()
        func waitForStatus() async throws {
            try await Task.sleep(for:.milliseconds(350))
            for _ in 0..<650 {
                if !state.busy && state.state != "detecting" { return }
                try await Task.sleep(for:.milliseconds(200))
            }
            exit(4)
        }
        try await waitForStatus()
        guard state.destination == .codex && started == nil else { exit(5) }
        if provider != .codex { state.select(provider); try await waitForStatus() }
        print(provider.rawValue, state.state)
        if !verify && state.state == "missing" {
            state.run("install")
            try await waitForStatus()
        }
        guard started == nil && state.destination == provider else { exit(6) }
        view.layoutSubtreeIfNeeded()
        if let bitmap = view.bitmapImageRepForCachingDisplay(in:view.bounds) {
            view.cacheDisplay(in:view.bounds,to:bitmap)
            try bitmap.representation(using:.png,properties:[:])?.write(to:URL(fileURLWithPath:args[4]))
        }
        if verify {
            guard state.ready else { exit(7) }
            await state.checkNative()
            for _ in 0..<20 where started == nil { try await Task.sleep(for:.milliseconds(100)) }
            guard started == provider && ChatDestination.saved == provider else {
                print("Connection check failed",state.error ?? "missing receipt");exit(8)
            }
        } else {
            guard state.state == "signedOut" && !state.canCheck else { exit(9) }
            await state.checkNative()
            guard started == nil && ChatDestination.saved == nil else { exit(10) }
        }
        state.cancel()
        print(provider.rawValue, verify ? "verified" : "blocked until sign-in")
        exit(0)
    }
}
