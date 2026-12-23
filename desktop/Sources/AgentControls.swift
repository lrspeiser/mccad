import SwiftUI
import WebKit

struct AgentControls: View {
    @ObservedObject var chat: CADChatState
    var provider: CADChatProvider = .codex
    @AppStorage("outpaceAgentPersonalContext") private var personal = false
    @AppStorage("outpaceQuickAnswers") private var quickAnswers = true
    @AppStorage("outpaceResearch") private var research = true
    @State private var settings = false
    private var agent:Bool {chat.history.mode == .agent}
    var body:some View {
        VStack(alignment:.leading,spacing:5) {
            HStack {
                Picker("Conversation",selection:Binding(get:{chat.history.mode},set:{_ = chat.setMode($0)})) {
                    Text("Agent").tag(ConversationMode.agent)
                    Text("Guided").tag(ConversationMode.guided)
                }.labelsHidden().pickerStyle(.segmented).controlSize(.small)
                    .disabled(chat.running || !chat.history.queue.isEmpty)
                Button {settings.toggle()} label: {Image(systemName:"info.circle")}
                    .buttonStyle(.plain).accessibilityLabel("Conversation settings")
                    .popover(isPresented:$settings) { details }
            }
            if agent && provider == .codex {
                Toggle("Parallel design", isOn: Binding(get: { chat.history.permitsTeam },
                                                       set: { chat.setParallelDesign($0) }))
                    .accessibilityIdentifier("outpace-parallel-design")
                    .disabled(chat.running || !chat.history.queue.isEmpty)
                Text(chat.history.permitsTeam
                     ? "Astra can use up to three extra Codex requests for independent parts."
                     : "Astra will design this project on its own.")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false, vertical:true)
            }
            if provider != .codex && agent {
                Text("Follow-ups queue. Switch to ChatGPT for live steering, parallel design, Luna or Codex memories and connections.")
                    .fixedSize(horizontal:false,vertical:true).font(.caption)
            }
            Text(agent ? (chat.history.sessionLink(provider) == nil ? "New project thread" : "Continuing this project") :
                 "Step by step · Outpace tools only")
                .font(.caption).foregroundStyle(agent ? OutpacePalette.teal : Color.secondary)
        }
    }

    private var details:some View {
        VStack(alignment:.leading,spacing:10) {
            Text("How chat works").font(.headline)
            Text("Agent continues a provider thread for this design when the account is identifiable. It can research, calculate, draw interactive views and stage CAD through Outpace. You choose what to apply.")
            Text("Each provider can keep its own history. A new thread keeps your Outpace messages and design.")
            Text("Guided uses a fresh session for each request and walks through the design steps. You can switch back to Agent later.")
            Toggle("Research new designs on the web", isOn: $research)
                .disabled(chat.running || !chat.history.queue.isEmpty)
            Text("Search availability depends on the provider. Reference images load from the source site.").foregroundStyle(.secondary)
            if provider == .codex {
            Toggle("Get quick answers with Luna", isOn: $quickAnswers)
                .disabled(chat.running || !chat.history.queue.isEmpty)
            Text("In Astra Agent chats, design questions can use an extra Codex request for an early suggestion. Luna sees a short text summary and has no tools.").foregroundStyle(.secondary)
            Toggle("Use my Codex memories and connections",isOn:$personal)
                .disabled(chat.running || !chat.history.queue.isEmpty)
            Text("Applies on this Mac, subject to Codex settings. Connections may share information with other services. Changing this setting starts a new thread.").foregroundStyle(.secondary)
            }
            if chat.history.sessionLink(provider) != nil {
                Button("Start new thread") { _ = chat.setMode(.agent,reset:true,provider:provider);settings=false }
                    .disabled(chat.running || !chat.history.queue.isEmpty)
            }
        }.font(.callout).fixedSize(horizontal:false,vertical:true).padding().frame(width:315)
    }
}

/// Isolate illustrations inside a script-only, opaque sandbox.
/// No message handler, file base, credentials, popups or navigation into Outpace.
struct InteractiveDrawing:View {
    let title:String
    let html:String
    let id:String
    var body:some View {
        Button {DrawingWindow.open(id:id,title:title,html:html)} label: {
            HStack {
                Image(systemName:"rectangle.on.rectangle.angled")
                VStack(alignment:.leading,spacing:4) {
                    Text(title).font(.callout.bold()).fixedSize(horizontal:false,vertical:true)
                    Text("Open interactive illustration").font(.caption)
                }
                Spacer()
                Image(systemName:"arrow.up.left.and.arrow.down.right")
            }.padding(11).foregroundStyle(OutpacePalette.teal)
                .background(OutpacePalette.teal.opacity(0.09),in:RoundedRectangle(cornerRadius:10))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).textSelection(.disabled)
    }
}

/// Keep each illustration alongside the main window so chat stays available.
@MainActor final class DrawingWindow:NSObject,NSWindowDelegate,WKNavigationDelegate {
    private static var visible:[String:DrawingWindow]=[:]
    let window:NSWindow
    let web:WKWebView
    let id:String

    @discardableResult
    static func open(id:String,title:String,html:String,offscreen:Bool=false)->DrawingWindow {
        let view=visible[id] ?? DrawingWindow(id:id,title:title,html:html)
        visible[id]=view
        if offscreen {
            view.window.setFrameOrigin(NSPoint(x:-4000,y:-4000))
            view.window.orderBack(nil)
        } else {
            view.window.makeKeyAndOrderFront(nil)
        }
        return view
    }

    private init(id:String,title:String,html:String) {
        self.id=id
        let config=WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.preferences.javaScriptCanOpenWindowsAutomatically=false
        let size=NSRect(x:0,y:0,width:860,height:540)
        web=WKWebView(frame:size,configuration:config)
        window=NSWindow(contentRect:size,styleMask:[.titled,.closable,.resizable,.miniaturizable],
                        backing:.buffered,defer:false)
        super.init()
        window.isReleasedWhenClosed=false
        window.title="Outpace illustration · "+title
        window.subtitle="Preview only · Changes here leave the CAD unchanged"
        window.appearance=NSAppearance(named:.darkAqua)
        window.minSize=NSSize(width:400,height:300)
        window.isRestorable=false
        window.contentView=web
        window.delegate=self
        window.center()
        web.navigationDelegate=self
        web.loadHTMLString(Self.page(html),baseURL:nil)
    }
    func windowWillClose(_ notification:Notification) {
        web.stopLoading()
        Self.visible.removeValue(forKey:id)
    }
    func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,
                 decisionHandler:@escaping (WKNavigationActionPolicy)->Void) {
        decisionHandler(Self.policy(action))
    }

    static func policy(_ action:WKNavigationAction) -> WKNavigationActionPolicy {
        let url=action.request.url?.absoluteString ?? ""
        return !action.shouldPerformDownload && action.targetFrame != nil &&
            (url=="about:blank" || url=="about:srcdoc") ? .allow:.cancel
    }

    static func page(_ html:String)->String {
        let src=html.replacingOccurrences(of:"&",with:"&amp;")
            .replacingOccurrences(of:"\"",with:"&quot;")
            .replacingOccurrences(of:"<",with:"&lt;").replacingOccurrences(of:">",with:"&gt;")
        return """
        <!doctype html><meta charset="utf-8">
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-src about:; img-src data:; base-uri 'none'; form-action 'none'; object-src 'none'; worker-src 'none'; connect-src 'none'">
        <style>
        body{background:#0c171c;margin:0;overflow:hidden}
        /* Resolve the scale during layout, including the first frame after reparenting.
           tan(atan2(a,b)) is a unitless ratio in WebKit on macOS 14. */
        iframe{--fit:min(1,tan(atan2(100vw,650px)),tan(atan2(100vh,425px)));
          display:block;border:0;transform-origin:0 0;transform:scale(var(--fit));
          width:calc(100vw / var(--fit));height:calc(100vh / var(--fit))}
        </style>
        <iframe sandbox="allow-scripts" referrerpolicy="no-referrer" srcdoc="&lt;style&gt;body{font:15px system-ui;color:#edf7f6;background:#0c171c;accent-color:#40e0c4}&lt;/style&gt;\(src)"></iframe>
        """
    }
}
