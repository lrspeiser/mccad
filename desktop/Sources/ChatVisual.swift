import SwiftUI
import WebKit

/// A comparison belongs to the message that introduced it. A later review
/// can change the canvas without rewriting an older set of alternatives.
struct ChatConcept: Codable, Equatable, Identifiable {
    let id, name, action, principle: String
    let scene: UseScene?

    init(_ concept: WorkflowConcept) {
        id = concept.id
        name = concept.name
        action = concept.diagram?.action ?? concept.approach
        principle = concept.diagram?.principle ?? "other"
        scene = concept.useView
    }

    static func snapshot(_ document:WorkflowDocument?, version:Int?, lines:[String]) -> [Self]? {
        guard let document, let version, document.review_version == version,
              let concepts = document.review?.concepts, (1...6).contains(concepts.count),
              concepts.count == lines.count,
              zip(concepts,lines).allSatisfy({ item,line in
                  line == item.name + " — " + (item.diagram?.action ?? item.approach)
              }) else { return nil }
        return concepts.map(Self.init)
    }
}

enum ChatVisual: Equatable {
    case comparison([ChatConcept])
    case drawing(String)

    var height: CGFloat {
        switch self {
        case .drawing: return 466
        case .comparison(let choices): return 30 + CGFloat((choices.count + 1)/2) * 254
        }
    }
    var identifier:String {
        switch self {
        case .drawing: return "chat-inline-drawing"
        case .comparison: return "chat-inline-comparison"
        }
    }
}

enum ExpandedVisual {
    case comparison([ChatConcept], Int, Bool)
    case illustration(String, LiveIllustration)
}

/// A single isolated page moves between the transcript and canvas. Reparenting
/// it keeps the current slider values and animation position without a JS bridge.
@MainActor final class LiveIllustration: NSObject, ObservableObject, WKNavigationDelegate {
    private weak var inline: NSView?
    private weak var enlarged: NSView?
    private var web: WKWebView?
    @Published private(set) var preview:NSImage?

    func mount(_ host:NSView, html:String?, large:Bool) {
        if large { enlarged = host } else { inline = host }
        if web == nil, let html {
            let configuration = WKWebViewConfiguration()
            configuration.websiteDataStore = .nonPersistent()
            configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
            configuration.mediaTypesRequiringUserActionForPlayback = .all
            let page = WKWebView(frame:host.bounds,configuration:configuration)
            page.navigationDelegate = self
            page.autoresizingMask = [.width, .height]
            page.underPageBackgroundColor = NSColor(OutpacePalette.surface)
            page.loadHTMLString(DrawingWindow.page(html),baseURL:nil)
            web = page
        }
        if large, let web {
            web.takeSnapshot(with:nil) { [weak self,weak host] image,_ in
                guard let self, let host, self.enlarged === host else { return }
                self.preview = image
            }
        }
        attach()
    }

    func unmount(_ host:NSView) {
        if enlarged === host {
            enlarged = nil
            DispatchQueue.main.async { [weak self] in
                if self?.enlarged == nil { self?.preview = nil }
            }
        }
        if inline === host { inline = nil }
        attach()
    }

    private func attach() {
        guard let web else { return }
        guard let host = enlarged ?? inline else {
            web.stopLoading()
            web.removeFromSuperview()
            self.web = nil
            return
        }
        guard web.superview !== host else {return}
        web.removeFromSuperview()
        web.frame = host.bounds
        host.addSubview(web)
    }

    func webView(_ webView: WKWebView, decidePolicyFor action:WKNavigationAction,
                 decisionHandler:@escaping (WKNavigationActionPolicy)->Void) {
        decisionHandler(DrawingWindow.policy(action))
    }
}

private struct IllustrationHost:NSViewRepresentable {
    let drawing: LiveIllustration
    var html:String? = nil
    func makeCoordinator() -> LiveIllustration { drawing }
    func makeNSView(context: Context) -> NSView {
        let host = NSView(frame:CGRect(x:0,y:0,width:660,height:350))
        drawing.mount(host,html:html,large:html == nil)
        return host
    }
    func updateNSView(_ host:NSView,context: Context) {}
    static func dismantleNSView(_ host:NSView,coordinator:LiveIllustration) {
        coordinator.unmount(host)
    }
}

private struct ConceptPicture:View {
    let item:ChatConcept
    var body:some View {
        ZStack {
            LinearGradient(colors:[Color(red:0.12,green:0.22,blue:0.26), OutpacePalette.surface],
                           startPoint:.top, endPoint:.bottom)
            if let scene = item.scene, let image = UseRenderer.picture(scene) {
                Image(nsImage:image).resizable().scaledToFit().accessibilityLabel(scene.caption)
            } else if item.principle != "other" {
                PrincipleSketch(principle:item.principle)
            } else {
                Text(item.action).font(.callout).padding(9)
            }
        }.clipShape(RoundedRectangle(cornerRadius:9))
    }
}

struct InlineVisual:View {
    let visual:ChatVisual
    let title:String
    let current:Bool
    let expand:(ExpandedVisual)->Void
    @StateObject private var drawing = LiveIllustration()

    var body:some View {
        VStack(alignment:.leading,spacing:6) {
            switch visual {
            case .comparison(let choices):
                Text("Concept illustrations").font(.caption).foregroundStyle(.secondary)
                LazyVGrid(columns:Array(repeating:GridItem(.flexible(minimum:0),spacing:8),
                                        count:min(2,choices.count)),spacing:8) {
                    ForEach(Array(choices.enumerated()),id:\.offset) { i,item in
                        Button {
                            expand(.comparison(choices,i,current))
                        } label: {
                            VStack(alignment:.leading,spacing:6) {
                                ConceptPicture(item:item).frame(height:112)
                                    .overlay(alignment:.topTrailing) {
                                        Image(systemName:"arrow.up.left.and.arrow.down.right")
                                            .font(.caption).foregroundStyle(OutpacePalette.teal).padding(7)
                                    }
                                Text(item.name).font(.system(size:13,weight:.semibold)).lineLimit(3)
                                    .fixedSize(horizontal:false,vertical:true)
                                Text(item.action).font(.system(size:12)).lineLimit(4).foregroundStyle(.secondary)
                                    .fixedSize(horizontal:false,vertical:true)
                                Spacer(minLength:0)
                            }.padding(8).frame(maxWidth:.infinity,alignment:.leading).frame(height:246)
                                .background(OutpacePalette.teal.opacity(0.06),in:RoundedRectangle(cornerRadius:11))
                                .overlay { RoundedRectangle(cornerRadius:11).stroke(OutpacePalette.teal.opacity(0.36)) }
                                .contentShape(Rectangle())
                        }.buttonStyle(.plain).help("Enlarge " + item.name + " on the right")
                            .accessibilityIdentifier("enlarge-concept-" + item.id)
                    }
                }
            case .drawing(let html):
                Button { expand(.illustration(title,drawing)) } label: {
                    HStack {
                        Text("Interactive illustration").foregroundStyle(.secondary)
                        Spacer()
                        Label("Enlarge",systemImage:"arrow.up.left.and.arrow.down.right")
                            .foregroundStyle(OutpacePalette.teal)
                    }.font(.callout).contentShape(Rectangle())
                }.buttonStyle(.plain).accessibilityIdentifier("enlarge-illustration")
                IllustrationHost(drawing:drawing,html:html)
                    .overlay {
                        if let image = drawing.preview {
                            Image(nsImage:image).resizable().scaledToFit()
                        }
                    }.clipShape(RoundedRectangle(cornerRadius:10))
            }
        }.frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
            .environment(\.colorScheme,.dark).tint(OutpacePalette.teal)
    }
}

struct VisualCanvas:View {
    let visual:ExpandedVisual
    let showOptions:()->Void
    let close:()->Void

    var body:some View {
        VStack(spacing:0) {
            HStack {
                Text("Illustration").foregroundStyle(OutpacePalette.teal)
                Spacer()
                Button(action:close) { Label("Close",systemImage:"xmark") }
                    .accessibilityIdentifier("close-chat-visual")
            }.padding(12)
            Divider()
            switch visual {
            case .illustration(let title,let drawing):
                Text(title).font(.headline).padding(12)
                IllustrationHost(drawing:drawing).id(ObjectIdentifier(drawing))
            case .comparison(let choices,let selected,let current):
                let item = choices[selected]
                Text(item.name).font(.title2.bold()).padding()
                ConceptPicture(item:item).padding(.horizontal,16)
                Text(item.action).font(.body).fixedSize(horizontal:false,vertical:true).padding()
                if let caption = item.scene?.caption, caption != item.action {
                    Text(caption).foregroundStyle(.secondary).padding(.horizontal,16)
                }
                if current {
                    Button("Review options",action:showOptions).padding()
                }
            }
        }.frame(minWidth:310,maxWidth:.infinity,maxHeight:.infinity)
            .background(OutpacePalette.surface)
    }
}
