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
        let section, concept: String?
        let position: Double?
        let movie: Bool?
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
        if let section = input.section {
            let doc=workflow.document
            var result: JSONObject = ["section":section,"brief_version":doc.brief_version,
                                      "stale":doc.reviewNeedsUpdate, "concepts":doc.review?.concepts.map(\.id) ?? []]
            if let version=doc.review_version {result["review_version"]=version}
            if let current=history.chosen(in:doc) {result["chosen"]=current.id}
            _ = NSApplication.shared
            NSApp.setActivationPolicy(.prohibited)
            if section == "simulate" {
                guard !doc.reviewNeedsUpdate else {throw ReviewError.invalid("Refresh the comparison for this brief.")}
                let options=Array(doc.motionConcepts.prefix(2))
                guard !options.isEmpty else {throw ReviewError.invalid("No motion sequence is available for these concepts.")}
                let rigs=options.compactMap {MotionRig($0)}
                guard rigs.count==options.count else {throw ReviewError.invalid("Unable to load the motion views.")}
                let t=min(1,max(0,input.position ?? 0))
                result["presentation"]="concept_motion"
                result["verified_physics"]=false
                result["concepts"]=options.map(\.id)
                result["playback_seconds"]=MotionMovie.duration
                result["position"]=t
                result["views"]=try rigs.map { rig in
                    ["name":rig.title,"phase":rig.phase(t).title,"action":rig.phase(t).action,
                     "phases":try JSONSerialization.jsonObject(with:JSONEncoder().encode(rig.phases))]
                }
                if input.image {
                    let frame=try MotionMovie.frame(rigs,at:t)
                    guard let png=NSBitmapImageRep(cgImage:frame).representation(using:.png,properties:[:]) else {
                        throw ReviewError.invalid("Could not export a motion frame.")
                    }
                    result["png_base64"]=png.base64EncodedString()
                }
                if input.movie == true {result["mp4_base64"]=try await MotionMovie.render(rigs).base64EncodedString()}
                FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:result))
                return
            }
            let summary:AnyView
            if ["environment","options"].contains(section),let board=ChatDecisions(history,doc) {
                result["text"]=board.copyText
                result["presentation"]="chat_decisions"
                result["confirmed"]=board.answered.compactMap { row in row.selection.map {row.choices[$0].title} }
                if let row=board.current {
                    result["question"]=row.question
                    result["choices"]=row.choices.map(\.title)
                }
                summary=AnyView(DecisionBoard(board:board,environment:section=="environment").frame(width:760))
            } else {
                switch section {
                case "environment":
                    guard let report=history.operatingReview ?? OperatingReview.legacy(history,doc) else {
                        throw ReviewError.invalid("Check the environment first.")
                    }
                    result["stale"]=report.brief_version != doc.brief_version
                    result["text"]=report.copied(.preferred)
                    summary=AnyView(VStack(alignment:.leading,spacing:16) {
                        EnvironmentDescription(report:report)
                        OperatingScene(report:report)
                        EnvironmentLimits(report:report,units:.preferred)
                    }.frame(width:540))
                case "options":
                    guard let review=doc.review else { throw ReviewError.invalid("Generate a comparison first.") }
                    result["text"]=([review.summary]+review.concepts.map(\.copied)).joined(separator:"\n\n")
                    summary=AnyView(ConceptGallery(review:review,selected:history.chosen(in:doc)?.id,
                        canChoose:!doc.reviewNeedsUpdate,model:{_ in nil},choose:nil).frame(width:880))
                case "design":
                    let id=input.concept ?? history.chosen(in:doc)?.id
                    guard !doc.reviewNeedsUpdate, let concept=doc.review?.concepts.first(where:{$0.id==id}) else {
                        throw ReviewError.invalid("Select a design from the current comparison.")
                    }
                    result["text"]=concept.copied
                    if let item=doc.evidence[concept.id],item.review_version==doc.review_version { result["linked_run"]=item.run }
                    summary=AnyView(ConceptDetail(concept:concept).frame(width:560))
                default: throw ReviewError.invalid("Unknown summary.")
                }
            }
            if input.image {
                let view=VStack(alignment:.leading,spacing:15) {
                    Text("Outpace   /   "+section.capitalized).font(.title2.bold()).foregroundStyle(OutpacePalette.teal)
                    summary
                }.padding(22).background(OutpacePalette.surface).environment(\.colorScheme,.dark)
                    .tint(OutpacePalette.teal).fixedSize()
                let renderer=ImageRenderer(content:view)
                renderer.scale=1.5
                let size=NSHostingView(rootView:view).fittingSize
                guard size.height <= 6000, size.width <= 1600, let image=renderer.cgImage,
                      let png=NSBitmapImageRep(cgImage:image).representation(using:.png,properties:[:]) else {
                    throw ReviewError.invalid("Cannot export this summary. Try the text version.")
                }
                result["png_base64"]=png.base64EncodedString()
            }
            FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:result))
            return
        }
        guard let report = history.operatingReview ?? OperatingReview.legacy(history,workflow.document) else {
            throw ReviewError.invalid("Check the project's operating environment first.")
        }
        if let choice = input.choice, !report.choices.contains(where: { $0.label == choice }) {
            throw ReviewError.invalid("Choose a current direction in Environment.")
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
