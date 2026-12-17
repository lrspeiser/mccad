import SwiftUI
import WebKit

extension ReviewItem {
    /// Stage IDs repeat across experiments. Only link a run with the same study key.
    func layoutCandidate(in study: GoalStudy, project: CADProjectKey) -> String? {
        guard projectID == project.project, branch == project.branch, isFlowLayout else { return nil }
        let command = json(folder.appendingPathComponent("command.json"))
        guard let key = command["key"] as? String else { return nil }
        return study.summary.finalists.first { key == "flow-" + study.run + "-" + $0.id }?.id
    }
}

struct LayoutComparison: View {
    let measures: DisplayUnits
    let study: GoalStudy
    let key: CADProjectKey
    let models: [ReviewItem]
    let selectConcept: (String) -> Void
    let open: (String) -> Void
    let generate: (String, String?) -> Void
    let canChoose: Bool
    let canGenerate: Bool
    @State private var page: String?
    @State private var replay: String?
    @State private var running = false
    @State private var showingReplay = false
    @State private var issue: String?
    @State private var notice: String?
    @State private var missingDiagram: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let notice {
                HStack {
                    Text(notice).foregroundStyle(OutpacePalette.teal)
                    if let id = missingDiagram {
                        Button("Generate blocking diagram") {
                            missingDiagram = nil
                            self.notice = nil
                            generate("Create a blocking diagram only for saved layout \(id). Use the saved study dimensions. Label it space only and keep it in preview.",nil)
                        }.disabled(!canGenerate)
                    }
                }.padding(9)
            }
            if showingReplay {
                HStack {
                    Button("Back to layouts", systemImage:"chevron.left") { showingReplay = false }
                    Spacer()
                    if running {
                        ProgressView().controlSize(.small)
                        Text("Running matched contact trials…")
                    } else {
                        Button("Run again", systemImage:"arrow.clockwise") { runComparison() }
                    }
                }.padding(9)
                if let replay {
                    ComparisonWebPage(measures: measures, html: replay, action: { _,_,_ in })
                        .accessibilityLabel("Pickup physics replay")
                } else {
                    ProgressView("Simulating both paths…").frame(maxWidth:.infinity,maxHeight:.infinity)
                }
            } else if let page {
                ComparisonWebPage(measures: measures, html: page, action: handle)
                    .accessibilityLabel("Compare layouts")
            } else if let issue {
                ContentUnavailableView("Comparison unavailable", systemImage: "square.on.square",
                    description: Text(issue))
            } else {
                ProgressView("Reading saved layouts…").frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .background(OutpacePalette.surface)
        .task {
            do {
                let result = try await GoalMCP().comparison(study: study, project: key)
                if !Task.isCancelled { page = result["html"] as? String }
            } catch {
                if !Task.isCancelled { issue = error.localizedDescription }
            }
        }
    }

    private func runComparison() {
        guard !running else { return }
        running = true
        notice = nil
        replay = nil
        Task {
            defer { running = false }
            do {
                let result = try await GoalMCP().comparison(study: study, project: key, simulate: true)
                guard let html = result["html"] as? String else {
                    throw ReviewError.invalid("This comparison did not return a replay.")
                }
                replay = html
            } catch {
                notice = error.localizedDescription
                showingReplay = false
            }
        }
    }

    private func handle(_ action: String, _ candidate: String, _ concept: String?) {
        if action == "select" {
            guard canChoose else { notice = "Check that the comparison is current and Chat is idle."; return }
            selectConcept(candidate)
            return
        }
        guard let row = study.summary.finalists.first(where: { $0.id == candidate }) else { return }
        missingDiagram = nil
        switch action {
        case "contact":
            showingReplay = true
            if replay == nil { runComparison() }
        case "generate":
            guard canGenerate else {notice = "Finish the current action first."; return}
            notice = nil
            generate("Develop layout \(row.id) (\(row.name)) into a working mechanism. Start with the limiting stage. Use our goals and references. Show actual parts, interfaces and a way to test them. Ask me one question at a time when a choice affects the design. Use \(DisplayUnits.preferred.rawValue) units. Preview before applying.",concept)
        case "blocks":
            if let model = models.first(where: { $0.layoutCandidate(in: study, project: key) == row.id }) {
                open(model.id)
            } else {
                missingDiagram = row.id
                notice = "No blocking diagram is saved for layout " + row.id + "."
            }
        default: break
        }
    }
}

private struct ComparisonWebPage: NSViewRepresentable {
    let measures: DisplayUnits
    let html: String
    let action: (String, String, String?) -> Void
    @MainActor final class Bridge: NSObject, WKScriptMessageHandler {
        var lastUnits: DisplayUnits?
        var action: ((String, String, String?) -> Void)?
        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard message.frameInfo.isMainFrame, message.webView?.url?.absoluteString == "about:blank",
                  let object = message.body as? [String:String],
                  let verb = object["action"], let id = object["candidate"] else { return }
            action?(verb, id, object["concept"])
        }
    }
    func makeCoordinator() -> Bridge { Bridge() }
    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.userContentController.addUserScript(measures.bootstrap)
        context.coordinator.lastUnits = measures
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(context.coordinator, name: "layoutAction")
        context.coordinator.action = action
        let web = WKWebView(frame: .zero, configuration: config)
        web.underPageBackgroundColor = NSColor(OutpacePalette.surface)
        web.loadHTMLString(html, baseURL: nil)
        return web
    }
    func updateNSView(_ web: WKWebView, context: Context) {
        if context.coordinator.lastUnits != measures {
            context.coordinator.lastUnits = measures
            measures.apply(to: web)
        }
        context.coordinator.action = action
    }
    static func dismantleNSView(_ web: WKWebView, coordinator: Bridge) {
        coordinator.action = nil
        web.configuration.userContentController.removeScriptMessageHandler(forName: "layoutAction")
        web.stopLoading()
    }
}
