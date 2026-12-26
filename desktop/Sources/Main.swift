import AppKit
import Darwin
import Foundation
import SwiftUI

@MainActor final class DesignSession {
    let chat = CADChatState()
    let workspace = OutpaceWorkspace()
}

@MainActor final class DesktopLaunch: ObservableObject {
    @Published var session: DesignSession? = ChatDestination.returning ? DesignSession() : nil
    @Published var offerSources = false
    var pendingFile: URL?

    func start() {
        let next = DesignSession()
        next.workspace.startupFile = pendingFile
        offerSources = pendingFile == nil
        pendingFile = nil
        session = next
    }
}

struct DesktopApp: App {
    @StateObject private var launch = DesktopLaunch()
    #if canImport(Sparkle)
    @StateObject private var updates = AppUpdates.shared
    #endif

    var body: some Scene {
        #if canImport(Sparkle)
        designWindow.commands {
            CommandGroup(after: .appInfo) {
                Button("Check for Updates…", action: updates.check)
                    .disabled(!updates.canCheck)
            }
        }
        Settings {
            TabView {
                UpdateSettings(updates:updates).tabItem { Label("General",systemImage:"gearshape") }
                if let current = launch.session {
                    ConnectionSettings(chat:current.chat)
                        .tabItem { Label("Connections",systemImage:"link") }
                }
            }.preferredColorScheme(.dark)
        }
        #else
        designWindow
        #endif
    }

    @SceneBuilder private var designWindow: some Scene {
        Window("Outpace", id: "outpace") {
            Group {
                if let current = launch.session {
                    ReviewWindow(chat:current.chat,workspace:current.workspace)
                        .sheet(isPresented:$launch.offerSources) {
                            ConnectionSettings(chat:current.chat,close:{launch.offerSources=false},setup:true)
                        }
                } else {
                    FirstRunScreen(connected:{ _ in launch.start() })
                        .frame(minWidth: 860,minHeight: 690)
                        .onOpenURL { if $0.isFileURL { launch.pendingFile = $0 } }
                }
            }.preferredColorScheme(.dark).tint(OutpacePalette.teal).accentColor(OutpacePalette.teal)
        }
        .defaultSize(width: 1360, height: 865)
        .commands {
            if let current = launch.session { WorkspaceCommands(workspace:current.workspace) }
            else { CommandGroup(replacing:.newItem) {} }
        }
    }
}

struct WorkspaceCommands: Commands {
    @ObservedObject var workspace: OutpaceWorkspace
    @Environment(\.openWindow) private var open
    var body:some Commands {
        CommandGroup(replacing:.newItem) {
            Button("New Project") { open(id:"outpace");workspace.newFile += 1 }.keyboardShortcut("n")
            Button("Open CAD…") { open(id:"outpace");workspace.openFile += 1 }.keyboardShortcut("o")
        }
    }
}

@main enum Main {
    static func main() {
        let command = Array(CommandLine.arguments.dropFirst())
        switch command.first {
        case "--ocr-pdf":
            do { try DocumentOCR.read(Array(command.dropFirst())) }
            catch { fail("Could not render this document for text recognition.") }
        case "--studio-client":
            runPython(["-m", "mccad.studio.client"] + command.dropFirst())
        case "--studio-turn":
            runPython(["-m", "mccad.studio.turn"] + command.dropFirst())
        case "--studio-tools":
            runPython(["-m", "mccad.studio.tools"] + command.dropFirst())
        case "--studio-export":
            runPython(["-m", "mccad.studio.exports"] + command.dropFirst())
        case "--studio-assembly":
            runPython(["-m", "mccad.studio.assembly_job"] + command.dropFirst())
        case "--studio-render":
            runPython(["-m", "mccad.studio.render"] + command.dropFirst())
        case "--kitbot-movie":
            guard command.count == 2 else { fail("Supply a KitBot report folder.") }
            MainActor.assumeIsolated { KitBotMovie.render(command[1]) }
        case "--kitbot":
            runPython(["-m", "mccad.kitbot"] + command.dropFirst())
        case "--goal-session":
            runPython(["-m","mccad.goal_session"] + command.dropFirst())
        case "--goal-preview":
            runPython(["-m", "mccad.partition_preview"] + command.dropFirst())
        case "--design-preview":
            Task { @MainActor in
                do { try await DesignPreview.run(); exit(0) }
                catch { fail(error.localizedDescription) }
            }
            RunLoop.main.run()
        case "--provider-setup":
            guard command.count == 3 else { fail("Choose a setup step and a provider.") }
            runPython(["-m", "mccad.provider_setup"] + command.dropFirst())
        case "--handoff-session":
            guard command.count == 5 else { fail("Missing handoff details.") }
            runPython(["-m", "mccad.handoff_session"] + command.dropFirst())
        case "--mcp":
            runPython(["-m", "mccad.mcp"])
        case "--api":
            runPython(["-m", "mccad.http"], allowLocalToken: true)
        case "--team-mcp":
            runPython(["-m", "mccad.team_client"] + command.dropFirst())
        case "--chat":
            guard let app = Bundle.main.executableURL else { fail("Missing Outpace executable.") }
            runPython(["-m", "mccad.desktop_chat", app.path])
        case "--quick-answer":
            runPython(["-m", "mccad.quick_answer"])
        case "--chat-mcp":
            guard command.count == 2 else { fail("Provide a CAD chat turn ID.") }
            runPython(["-m", "mccad.chat_tools", command[1]])
        case "--install":
            guard command.count == 2 else { fail("Provide one CAD file.") }
            runPython(["-m", "mccad.imports", "--install", command[1]])
        case "--workflow":
            runPython(["-m", "mccad.desktop_workflow"] + command.dropFirst())
        case "--project":
            runPython(["-m", "mccad.desktop_project"] + command.dropFirst())
        case "--install-wcp":
            runPython(["-m", "mccad.wcp"] + command.dropFirst())
        case "--geometry-edges":
            runPython(["-m", "mccad.metrology"])
        case "--engine-check":
            runPython(["-m", "mccad.desktop_check"])
        case "--mcp-config":
            if command.count == 1 {
                print(AppPaths.agentConfig)
            } else if command.count == 2, let client = AgentConnection(rawValue: command[1]) {
                print(client.command)
            } else {
                fail("Choose codex, claude or gemini, or omit the client for JSON.")
            }
        case "--evidence-check":
            do {
                guard command.count == 2, let item = ReviewItem.load(folder: URL(fileURLWithPath: command[1]), sample: false),
                      let validation = try ValidationEvidence(item),
                      validation.wiring != nil || validation.machining != nil || validation.checks != nil || validation.picture != nil || validation.robots != nil
                else { throw ReviewError.invalid("Provide a validation run directory.") }
                _ = try HarnessReview.load(item)
                let model = try ReviewScene(data: item.checkedViewer())
                if item.fabricationFiles.contains("export.json") {
                    for name in item.fabricationFiles {
                        _ = try item.checkedFile(item.folder.appendingPathComponent(name))
                    }
                    print(item.subtitle, item.fabricationFiles.count, "verified files")
                }
                for name in validation.scenes {
                    _ = try ReviewScene(data: item.checkedFile(item.folder.appendingPathComponent(name)))
                    if name.hasPrefix("candidate-") {
                        _ = try item.checkedFile(item.folder.appendingPathComponent(name).deletingPathExtension().appendingPathExtension("step"))
                    }
                }
                if let wiring = validation.wiring, item.viewer.lastPathComponent.hasSuffix("wired.glb") {
                    for cable in wiring.routes.keys where !model.names.contains("wire_" + cable) {
                        throw ReviewError.invalid("Cable absent from scene: " + cable)
                    }
                }
                print(item.viewer.lastPathComponent, model.names.count, "objects,", validation.scenes.count, "scenes")
            } catch { fail(error.localizedDescription) }
        case "--viewer-check":
            do { try checkViewer() }
            catch { fail(error.localizedDescription) }
        case nil:
            DesktopApp.main()
        default:
            fail("Use --kitbot, --mcp, --api, --team-mcp, --chat, --install, --project, --install-wcp, --engine-check, --goal-preview, --viewer-check, --mcp-config or --evidence-check.")
        }
    }

    private static func runPython(_ args: [String], allowLocalToken: Bool = false) -> Never {
        let engine = AppPaths.engine
        let runtime = engine.appendingPathComponent("Python")
        let python = runtime.appendingPathComponent("bin/python3.12")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            fail("The bundled Outpace runtime is missing.")
        }
        do { try AppPaths.ensureWorkspace() }
        catch { fail(error.localizedDescription) }
        setenv("MCCAD_OUT", AppPaths.workspace.path, 1)
        setenv("MCCAD_DESKTOP", "1", 1)
        if let executable = Bundle.main.executableURL { setenv("MCCAD_EXECUTABLE", executable.path, 1) }
        setenv("PYTHONHOME", runtime.path, 1)
        setenv("PYTHONPATH", engine.path, 1)
        // Child CAD workers must keep the packaged module search path even in a source checkout.
        setenv("PYTHONSAFEPATH", "1", 1)
        setenv("PYTHONNOUSERSITE", "1", 1)
        setenv("PYTHONDONTWRITEBYTECODE", "1", 1)
        unsetenv("VIRTUAL_ENV")
        unsetenv("MCCAD_PROJECTS")
        if allowLocalToken { unsetenv("MCCAD_TEAM") }
        else { unsetenv("MCCAD_TOKEN") }
        var argv = ([python.path, "-P"] + args).map { strdup($0) }
        argv.append(nil)
        argv.withUnsafeMutableBufferPointer { bytes in
            _ = execv(python.path, bytes.baseAddress!)
        }
        fail("Could not launch bundled Python: " + String(cString: strerror(errno)))
    }

    private static func checkViewer() throws {
        let files = try FileManager.default.contentsOfDirectory(at: AppPaths.samples,
            includingPropertiesForKeys: nil)
        let demos = files.compactMap { ReviewItem.load(folder: $0, sample: true) }
        guard demos.count == 2 else { throw ReviewError.invalid("Expected two review samples.") }
        for item in demos {
            let model = try ReviewScene(data: item.checkedViewer())
            let report = ReviewEvidence(item)
            guard model.names.count == 212, model.names.contains("cargo_reference"),
                !report.checks.isEmpty, !report.features.isEmpty, !report.purchase.isEmpty else {
                throw ReviewError.invalid("Incomplete sample data.")
            }
            let size = model.sizeMetres
            guard let cargo = model.centre(of: "cargo_reference"),
                abs(size.x - 0.8255) < 0.001, abs(size.z - 0.8255) < 0.001,
                abs(cargo.x - 0.3302) < 0.0001, abs(cargo.z + 0.3302) < 0.0001,
                (0.34...0.36).contains(cargo.y)
            else { throw ReviewError.invalid("Viewer placement disagrees with the robot STEP.") }
            let collisions = model.update(active: "cargo_reference", cadOffset: SIMD3(0, 0, -155),
                highlighted: [], hidden: [])
            guard !collisions.isEmpty else { throw ReviewError.invalid("Move preview failed to flag overlaps.") }
            print("\(item.title): \(model.names.count) parts, \(report.features.count) features, \(report.purchase.count) buy lines, \(collisions.count) preview overlaps")
        }
    }

    private static func fail(_ message: String) -> Never {
        FileHandle.standardError.write(Data((message + "\n").utf8))
        exit(1)
    }
}
