import SwiftUI
import AppKit

/// Read-only export of the same presentation as Design. Never create a
/// CADChatState here, as initialization can persist a new conversation.
@MainActor enum DesignPreview {
    struct Request: Decodable {
        let project, branch: String
        let choice: String?
        let image: Bool
        let comparison: Bool?
    }
    static func run() async throws {
        let input = try JSONDecoder().decode(Request.self, from: FileHandle.standardInput.readDataToEndOfFile())
        let key = CADProjectKey(project:input.project,branch:input.branch)
        guard !FileManager.default.fileExists(atPath: AppPaths.workspace.appendingPathComponent("desktop/no-selection").path),
              let history = CADChatLibrary(workspace:AppPaths.workspace).active, history.key == key else {
            throw ReviewError.invalid("Open the requested project and branch first.")
        }
        let workflow = WorkflowState()
        workflow.open(key)
        guard let report = history.operatingReview ?? OperatingReview.legacy(history,workflow.document) else {
            throw ReviewError.invalid("Check the project's operating environment first.")
        }
        if let choice = input.choice, !report.choices.contains(where: { $0.label == choice }) {
            throw ReviewError.invalid("Choose a current option from Design.")
        }
        var result: JSONObject = ["project":key.project, "branch":key.branch,
            "brief_version":workflow.document.brief_version, "question":report.question,
            "choices":report.choices.map(\.label), "stale":report.brief_version != workflow.document.brief_version,
            "selected":input.choice ?? report.answer ?? "", "confirmed":report.answer ?? "",
            "units":DisplayUnits.preferred.rawValue, "scene":report.scene,
            "limits":report.limits.map { [$0.kind,$0.label,$0.value(.metric)] }]
        if input.comparison == true {
            guard let study = history.flowStudies?.last, study.base == history.revision else {
                throw ReviewError.invalid("No current flow study for this revision.")
            }
            result["comparison"] = try await GoalMCP().comparison(study:study, project:key)
        }
        if input.image {
            _ = NSApplication.shared
            NSApp.setActivationPolicy(.prohibited)
            var examples: RouteExamples?
            if let study = history.flowStudies?.last, study.base == history.revision, report.scene == "robot_field",
               report.brief_version == workflow.document.brief_version {
                examples = try? await GoalMCP().routeExamples(study:study,project:key)
            }
            if let examples, examples.matches(report) {
                result["preview"] = try JSONSerialization.jsonObject(with:JSONEncoder().encode(examples))
            }
            let drawing = OperatingScene(report:report,selection:input.choice ?? report.answer, examples:examples)
                .frame(width:800).environment(\.colorScheme,.dark)
            let renderer = ImageRenderer(content:drawing)
            renderer.scale = 1.5
            guard let image = renderer.cgImage,
                  let png = NSBitmapImageRep(cgImage:image).representation(using:.png,properties:[:]) else {
                throw ReviewError.invalid("Unable to render the design diagram.")
            }
            result["png_base64"] = png.base64EncodedString()
        }
        FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:result))
    }
}
