// Opt-in test host for the desktop chat. Run only in a disposable workspace.
// Child actions delegate to the installed app including its own scoped MCP server.
import AppKit
import AVKit
import SwiftUI
import SceneKit
import WebKit
import PDFKit
import CryptoKit

@main @MainActor enum UserChat {
    static func main() {
        guard CommandLine.arguments.dropFirst().first == "--test-user" else {
            let app = ProcessInfo.processInfo.environment["OUTPACE_TEST_EXECUTABLE"]!
            let args = ([app] + CommandLine.arguments.dropFirst()).map { strdup($0) } + [nil]
            args.withUnsafeBufferPointer { _ = execv(app,$0.baseAddress!) }
            exit(2)
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        Task {
            do { try await run() }
            catch { print("Failed",error);exit(1) }
        }
        NSApp.run()
    }
    static func partView(_ root:NSView) -> PartView? {
        if let view=root as? PartView,view.scene != nil {return view}
        for child in root.subviews {
            if let view=partView(child) {return view}
        }
        return nil
    }
    static func videoView(_ root:NSView) -> AVPlayerView? {
        if let view=root as? AVPlayerView {return view}
        for child in root.subviews {
            if let view=videoView(child) {return view}
        }
        return nil
    }

    static func webView(_ root:NSView) -> WKWebView? {
        if let web=root as? WKWebView {return web}
        for child in root.subviews {
            if let web=webView(child) {return web}
        }
        return nil
    }
    static func inputField(_ root:NSView) -> NSTextView? {
        if let current=root.window?.firstResponder as? NSTextView,
           current.accessibilityIdentifier()=="cad-chat-input",!current.isHiddenOrHasHiddenAncestor {return current}
        guard !root.isHiddenOrHasHiddenAncestor else {return nil}
        if let field=root as? NSTextView,field.accessibilityIdentifier()=="cad-chat-input" {return field}
        for child in root.subviews {
            if let field=inputField(child) {return field}
        }
        return nil
    }

    static func drawings(_ root:NSView) -> [WKWebView] {
        if root.isHiddenOrHasHiddenAncestor {return []}
        if let web = root as? WKWebView {return web.navigationDelegate is LiveIllustration && !web.visibleRect.isEmpty ? [web] : []}
        return root.subviews.flatMap(drawings)
    }

    static func transcript(_ root:NSView) -> TranscriptView? {
        guard !root.isHiddenOrHasHiddenAncestor else { return nil }
        if let view = root as? TranscriptView { return view }
        for subview in root.subviews {
            if let view = transcript(subview) { return view }
        }
        return nil
    }

    static var displayed=false
    static var heldWindow:NSWindow?
    static var currentChat:CADChatState?
    static func snapshot(_ host:NSView,workspace:OutpaceWorkspace) async -> NSBitmapImageRep? {
        let studio=workspace.page == .assembly && workspace.result == nil && !workspace.drawingMode
        host.layoutSubtreeIfNeeded()
        if let bmp=host.bitmapImageRepForCachingDisplay(in:host.bounds) {
            host.cacheDisplay(in:host.bounds,to:bmp)
            // WebKit renders out of process. Capture only the clipped, visible page.
            for web in drawings(host) + (studio ? [webView(host)].compactMap { $0 } : []) {
                let clip = web.visibleRect
                var rect = web.convert(web.bounds,to:host)
                var visible = web.convert(clip,to:host)
                if host.isFlipped {
                    rect.origin.y = host.bounds.height - rect.maxY
                    visible.origin.y = host.bounds.height - visible.maxY
                }
                if let snapshot = try? await web.takeSnapshot(configuration:nil),
                   let image=snapshot.cgImage(forProposedRect:nil,context:nil,hints:nil),
                   let cg=NSGraphicsContext(bitmapImageRep:bmp)?.cgContext {
                    cg.saveGState()
                    cg.concatenate(cg.ctm.inverted())
                    cg.scaleBy(x:CGFloat(bmp.pixelsWide)/host.bounds.width,
                               y:CGFloat(bmp.pixelsHigh)/host.bounds.height)
                    cg.clip(to:visible)
                    cg.draw(image,in:rect)
                    cg.restoreGState()
                    cg.flush()
                }
            }
            // AppKit's cache omits the native SceneKit Metal layer.
            // Drawing already contains its own frozen image. Overlaying the live
            // scene on top would hide the user's strokes and whiteboard controls.
            if !studio, !workspace.drawingMode, let view=partView(host), let context=NSGraphicsContext(bitmapImageRep:bmp),
               let image=view.snapshot().cgImage(forProposedRect:nil,context:nil,hints:nil) {
                var rect=view.convert(view.bounds,to:host)
                if host.isFlipped { rect.origin.y=host.bounds.height-rect.maxY }
                let cg=context.cgContext
                cg.saveGState()
                cg.concatenate(cg.ctm.inverted())
                cg.scaleBy(x:CGFloat(bmp.pixelsWide)/host.bounds.width,
                           y:CGFloat(bmp.pixelsHigh)/host.bounds.height)
                cg.setBlendMode(.lighten)
                cg.draw(image,in:rect)
                cg.restoreGState()
                cg.flush()
            }
            return bmp
        }
        return nil
    }

    // Record the real native window, including the otherwise uncacheable Metal layers.
    // Only the isolated test window receives pointer events. Never move the user's mouse.
    @MainActor final class Recording {
        var location = NSPoint(x:700,y:450)
        var pressed = -1.0
        var task: Task<Void,Never>?
        var clock:Double { ProcessInfo.processInfo.systemUptime }
        func start(_ folder:URL,host:NSView,workspace:OutpaceWorkspace) throws {
            try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:false)
            task = Task { @MainActor in
                while !Task.isCancelled {
                    let start = clock
                    let point = location
                    let pulse = start - pressed
                    if let bmp = await snapshot(host,workspace:workspace) {
                        autoreleasepool {
                            let sx = CGFloat(bmp.pixelsWide)/host.bounds.width
                            let sy = CGFloat(bmp.pixelsHigh)/host.bounds.height
                            if let context = NSGraphicsContext(bitmapImageRep:bmp) {
                                NSGraphicsContext.saveGraphicsState()
                                NSGraphicsContext.current = context
                                let cg=context.cgContext
                                cg.concatenate(cg.ctm.inverted())
                                cg.scaleBy(x:sx,y:sy)
                                let x = point.x, y = host.bounds.height-point.y
                                let r = pulse < 0.5 ? 17 + 35*pulse : 14
                                let halo = NSBezierPath(ovalIn:NSRect(x:x-r,y:y-r,width:2*r,height:2*r))
                                NSColor.systemYellow.withAlphaComponent(0.25).setFill()
                                halo.fill()
                                NSColor.systemYellow.setStroke()
                                halo.lineWidth = pulse < 0.5 ? 4 : 1.5
                                halo.stroke()
                                let cursor=NSCursor.arrow, size=cursor.image.size,hot=cursor.hotSpot
                                cursor.image.draw(in:NSRect(x:x-hot.x*1.55,y:y-(size.height-hot.y)*1.55,
                                    width:size.width*1.55,height:size.height*1.55))
                                cg.flush()
                                NSGraphicsContext.restoreGraphicsState()
                            }
                            let file=folder.appendingPathComponent(String(format:"%.6f.jpg",start))
                            if let bytes=bmp.representation(using:.jpeg,properties:[.compressionFactor:0.86]){
                                do { try bytes.write(to:file) } catch { task?.cancel() }
                            }
                        }
                    }
                    try? await Task.sleep(nanoseconds:UInt64(max(0.012,0.135-(clock-start))*1e9))
                }
            }
        }
        func type(_ typing:String,in field:NSTextView) async throws {
            if task != nil && typing.count < 500 {
                for i in stride(from:0,to:typing.count,by:4) {
                    field.insertText(String(typing.dropFirst(i).prefix(4)),replacementRange:NSRange(location:field.string.utf16.count,length:0))
                    try await Task.sleep(nanoseconds:85_000_000)
                }
            } else { field.insertText(typing,replacementRange:NSRange(location:0,length:0)) }
            try await Task.sleep(nanoseconds:230_000_000)
        }
        func move(to end:NSPoint,in surface:NSView,window:NSWindow) async throws {
            guard task != nil else {return}
            let old=location, length=hypot(old.x-end.x,old.y-end.y)
            let frames=Int(min(38,14+length/39))
            for i in 1...frames {
                let t=Double(i)/Double(frames), fraction=t*t*(3-2*t)
                location=NSPoint(x:old.x+(end.x-old.x)*fraction,y:old.y+(end.y-old.y)*fraction)
                let p=NSPoint(x:location.x,y:surface.isFlipped ? location.y : surface.bounds.height-location.y)
                if let event=NSEvent.mouseEvent(with:.mouseMoved,location:surface.convert(p,to:nil),modifierFlags:[],
                    timestamp:clock,windowNumber:window.windowNumber,context:nil,eventNumber:i,clickCount:0,pressure:0) {
                    window.sendEvent(event)
                }
                try await Task.sleep(nanoseconds:32_000_000)
            }
            try await Task.sleep(nanoseconds:180_000_000)
        }
    }

    static func run() async throws {
        let output=URL(fileURLWithPath:CommandLine.arguments[2],isDirectory:true)
        precondition(AppPaths.workspace.standardizedFileURL == output.appendingPathComponent("workspace",isDirectory:true).standardizedFileURL)
        OutpaceClipboard.board = .withUniqueName()
        defer { OutpaceClipboard.board.releaseGlobally() }
        if CommandLine.arguments.contains("--attachments-only") {
            // Supply real booleans in the isolated test process without persisting defaults.
            var flags = UserDefaults.standard.volatileDomain(forName: UserDefaults.argumentDomain)
            for key in ["outpaceResearch","outpaceQuickAnswers","outpaceAgentPersonalContext"] { flags[key]=false }
            UserDefaults.standard.setVolatileDomain(flags, forName:UserDefaults.argumentDomain)
        }
        let chat=CADChatState()
        // Catch an off-main restore even on a machine where the SwiftUI redraw
        // fits on the smaller cooperative thread stack.
        let observer = chat.$progress.sink { _ in
            precondition(Thread.isMainThread, "CAD Chat published progress off the main thread")
        }
        defer {observer.cancel()}
        let workspace=OutpaceWorkspace()
        workspace.page = .design
        let win=NSWindow(contentRect:NSRect(x:-4000,y:-4000,width:1420,height:925),styleMask:[.borderless],backing:.buffered,defer:false)
        let host=NSHostingView(rootView: ReviewWindow(chat:chat,workspace:workspace)
            .frame(width:1420,height:925).environment(\.colorScheme,.dark).tint(OutpacePalette.teal))
        win.appearance=NSAppearance(named:.darkAqua)
        win.contentView=host
        win.orderBack(nil)
        heldWindow=win
        currentChat=chat
        win.isReleasedWhenClosed=false
        NotificationCenter.default.addObserver(forName:NSWindow.willCloseNotification,object:win,queue:.main) { _ in
            Task { @MainActor in
                if currentChat?.running == true { return }
                _=currentChat?.saveDraft()
                exit(0)
            }
        }
        try await Task.sleep(nanoseconds:900_000_000)
        let recording=Recording()
        while let line=await Task.detached(operation:{readLine()}).value {
            let input=try JSONSerialization.jsonObject(with:Data(line.utf8)) as! JSONObject
            var result:JSONObject=[:]
            let chat = workspace.page == .assembly ? workspace.placementChat : chat
            if input["attach_telemetry"] as? Bool == true {
                do {
                    let staged=output.appendingPathComponent("power-runs")
                    let logs:[URL]
                    if FileManager.default.fileExists(atPath:staged.path) {
                        guard staged.resolvingSymlinksInPath().deletingLastPathComponent().path == output.resolvingSymlinksInPath().path else {throw CocoaError(.fileReadCorruptFile)}
                        logs=try FileManager.default.contentsOfDirectory(at:staged,includingPropertiesForKeys:nil,options:.skipsHiddenFiles).sorted{$0.lastPathComponent < $1.lastPathComponent}
                    } else {
                        logs=["calibration","holdout"].map {output.appendingPathComponent($0+".wpilog")}
                    }
                    try AssemblyEvidence.attach(logs,to:chat.placement)
                    result["recordingCount"]=logs.count
                    result["attached"]=true
                } catch { result["rejected"]="Open a STEP and attach a supported test dataset." }
            }
            if let file=input["import_step"] as? String,
               file == (file as NSString).lastPathComponent, ["step","stp"].contains((file as NSString).pathExtension.lowercased()) {
                let url=output.appendingPathComponent(file)
                if url.resolvingSymlinksInPath().deletingLastPathComponent().path == output.resolvingSymlinksInPath().path {
                    workspace.request("import",file:url)
                }
            }
            if let name=input["record"] as? String {
                if name == "" { recording.task?.cancel(); recording.task=nil }
                else if recording.task == nil && name.range(of:"^[a-z0-9_-]{1,40}$",options:.regularExpression) != nil {
                    try recording.start(output.appendingPathComponent(name),host:host,workspace:workspace)
                }
            }
            let target = win.attachedSheet ?? win
            if let x=input["point_x"] as? Double,let y=input["point_y"] as? Double {
                try await recording.move(to:NSPoint(x:x,y:y),in:target.contentView ?? host,window:target)
            }
            let surface = target.contentView ?? host
            if let pairs = input["drag"] as? [[Double]] {
                if (2...180).contains(pairs.count), pairs.allSatisfy({
                    $0.count == 2 && $0[0] >= 0 && $0[1] >= 0 &&
                    $0[0] < surface.bounds.width && $0[1] < surface.bounds.height
                }) {
                    let points = pairs.map { NSPoint(x:$0[0],y:$0[1]) }
                    try await recording.move(to:points[0],in:surface,window:target)
                    recording.pressed=recording.clock
                    for (i,p) in (points + [points.last!]).enumerated() {
                        let kind:NSEvent.EventType = i == 0 ? .leftMouseDown :
                            (i == points.count ? .leftMouseUp : .leftMouseDragged)
                        recording.location=p
                        let local = NSPoint(x:p.x,y:surface.isFlipped ? p.y : surface.bounds.height-p.y)
                        guard let event=NSEvent.mouseEvent(with:kind,location:surface.convert(local,to:nil),
                            modifierFlags:[],timestamp:recording.clock,windowNumber:target.windowNumber,
                            context:nil,eventNumber:1,clickCount:1,pressure:1) else {throw CocoaError(.fileReadUnknown)}
                        target.sendEvent(event)
                        try await Task.sleep(nanoseconds:32_000_000)
                    }
                } else { result["rejected"]="Expected 2–180 points inside the current test surface" }
            }
            if let x = input["click_x"] as? Double, let y = input["click_y"] as? Double,
               x >= 0, y >= 0, x < surface.bounds.width, y < surface.bounds.height {
                try await recording.move(to:NSPoint(x:x,y:y),in:surface,window:target)
                recording.pressed=recording.clock
                let local = NSPoint(x:x,y:surface.isFlipped ? y : surface.bounds.height-y)
                for kind:NSEvent.EventType in [.leftMouseDown,.leftMouseUp] {
                    guard let event=NSEvent.mouseEvent(with:kind,location:surface.convert(local,to:nil),modifierFlags:[],
                        timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:target.windowNumber,
                        context:nil,eventNumber:1,clickCount:1,pressure:1) else {throw CocoaError(.fileReadUnknown)}
                    target.sendEvent(event)
                }
                try await Task.sleep(nanoseconds:350_000_000)
            }
            if let page = input["source_page"] as? Int, let source = input["source_id"] as? String {
                if let view = transcript(host), let storage = view.textStorage {
                    var selection: (URL,Int)?
                    storage.enumerateAttribute(.link,in:NSRange(location:0,length:storage.length)) { raw, range, stop in
                        if let url = raw as? URL, url.scheme == "outpace-pdf", url.host == source,
                           url.lastPathComponent == String(page),
                           (input["link_title"] as? String).map({ storage.attributedSubstring(from:range).string.contains($0) }) ?? true {
                            selection = (url,range.location)
                            stop.pointee = true
                        }
                    }
                    if let (link,position) = selection {
                        view.scrollRangeToVisible(NSRange(location:position,length:1))
                        view.clicked(onLink:link,at:position)
                        try await Task.sleep(nanoseconds:250_000_000)
                        if let window = NSApp.windows.first(where:{ $0.isVisible && $0.contentView is PDFView }),
                           let pdf = window.contentView as? PDFView, let doc = pdf.document, let current = pdf.currentPage {
                            result["sourcePage"] = doc.index(for:current) + 1
                            result["sourcePages"] = doc.pageCount
                            result["sourceHighlights"] = pdf.highlightedSelections?.count ?? 0
                            window.close()
                        } else { result["rejected"] = "The linked PDF did not open" }
                    } else { result["rejected"] = "No matching page link in this chat" }
                } else { result["rejected"] = "No visible conversation" }
            }
            if input["new_design"] as? Bool == true {
                if chat.running || !chat.draft.isEmpty || !chat.history.queue.isEmpty {
                    result["rejected"]="Busy or draft present"
                } else {
                    let before=chat.history.key
                    // Same command path as File > New Project.
                    workspace.newFile += 1
                    try await Task.sleep(nanoseconds:700_000_000)
                    if before == chat.history.key {result["rejected"]="New Project did not open"}
                }
            }
            if let text = input["sketch_note"] as? String {
                if workspace.drawingMode, let pad=workspace.sketchPad, !chat.running,
                   pad.note.isEmpty, !pad.viewOnly, !pad.busy, win.attachedSheet == nil,
                   !text.isEmpty, text.utf8.count <= 4000,
                   let field=win.firstResponder as? NSTextView, field.isEditable,
                   field.string.isEmpty, field !== inputField(host) {
                    try await recording.type(text, in:field)
                    result["noteBytes"]=pad.note.utf8.count
                    if pad.note.isEmpty { result["rejected"]="Drawing note did not receive input" }
                } else { result["rejected"]="Focus the empty Drawing note first" }
            }
            if let name = input["design_name"] as? String {
                if let field = target.firstResponder as? NSTextView, field.isEditable, field.string.isEmpty,
                   win.attachedSheet != nil || field.isFieldEditor {
                    field.insertText(name,replacementRange:NSRange(location:0,length:0))
                    try await Task.sleep(nanoseconds:250_000_000)
                } else { result["rejected"] = "Focus the empty design name first" }
            }
            if let typing=input["typing"] as? String {
                guard (!chat.running || chat.canSteer), chat.draft.isEmpty, chat.history.queue.isEmpty,
                      let field=inputField(host), field.string.isEmpty else {
                    print("OUTPACE_REPLY {\"rejected\":\"No empty CAD Chat composer\"}")
                    fflush(stdout)
                    continue
                }
                try await recording.type(typing,in:field)
            }
            if input["return"] as? Bool == true {
                if let field=inputField(host),(!chat.running || chat.canSteer),!chat.draft.isEmpty,field.string==chat.draft,
                   let event=NSEvent.keyEvent(with:.keyDown,location:.zero,modifierFlags:[],
                    timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:win.windowNumber,
                    context:nil,characters:"\r",charactersIgnoringModifiers:"\r",isARepeat:false,keyCode:36) {
                    field.keyDown(with:event)
                    try await Task.sleep(nanoseconds:250_000_000)
                } else {result["rejected"]="No unsent message in CAD Chat"}
            }
            if input["show"] as? Bool == true {
                if !displayed {
                    displayed=true
                    NSApp.setActivationPolicy(.accessory)
                    win.styleMask=[.titled,.closable,.miniaturizable,.resizable]
                    win.title="Outpace — Live MCP test · Isolated workspace"
                    host.rootView=ReviewWindow(chat:chat,workspace:workspace)
                        .frame(width:nil,height:nil).environment(\.colorScheme,.dark).tint(OutpacePalette.teal)
                    let frame=NSScreen.main?.visibleFrame ?? NSRect(x:0,y:0,width:1420,height:925)
                    win.setContentSize(NSSize(width:min(frame.width-24,1420),height:min(frame.height-60,925)))
                    win.center()
                }
                win.makeKeyAndOrderFront(nil)
                NSApp.activate(ignoringOtherApps:true)
                result["visible"]=win.isVisible
            }
            if let kind = input["reveal_visual"] as? String {
                if let view = transcript(host),
                   let panel = view.subviews.last(where: { $0.identifier?.rawValue == "chat-inline-" + kind }) {
                    let top = max(0,min(view.bounds.height-view.visibleRect.height,panel.frame.minY-65))
                    view.scroll(NSPoint(x:0,y:top))
                    view.trackPosition()
                    try await Task.sleep(nanoseconds:600_000_000)
                } else { result["rejected"] = "No matching visual in this conversation" }
            }
            if let name=input["visual"] as? String,
               name.range(of:"^[a-z0-9_-]{1,48}$",options:.regularExpression) != nil {
                if let message=chat.history.messages.last(where:{$0.visual != nil}),let html=message.visual {
                    let drawing=DrawingWindow.open(id:message.id,title:message.text,html:html,offscreen:true)
                    defer {drawing.window.close()}
                    try await Task.sleep(nanoseconds:1_200_000_000)
                    let web=drawing.web
                    if let x=input["visual_x"] as? Double, let y=input["visual_y"] as? Double,
                       (0...1).contains(x), (0...1).contains(y) {
                        let local=NSPoint(x:x*web.bounds.width,y:(web.isFlipped ? y : 1-y)*web.bounds.height)
                        let point=web.convert(local,to:nil)
                        for kind:NSEvent.EventType in [.leftMouseDown,.leftMouseUp] {
                            if let e=NSEvent.mouseEvent(with:kind,location:point,modifierFlags:[],timestamp:ProcessInfo.processInfo.systemUptime,
                                windowNumber:drawing.window.windowNumber,context:nil,eventNumber:1,clickCount:1,pressure:1) {
                                if let target=web.hitTest(point) {
                                    if kind == .leftMouseDown {target.mouseDown(with:e)}
                                    else {target.mouseUp(with:e)}
                                }
                            }
                        }
                        try await Task.sleep(nanoseconds:500_000_000)
                    }
                    let image=try await web.takeSnapshot(configuration:nil)
                    if let tiff=image.tiffRepresentation,let bmp=NSBitmapImageRep(data:tiff) {
                        try bmp.representation(using:.png,properties:[:])!.write(to:output.appendingPathComponent(name+".png"))
                        result["illustration"]=message.text
                    }
                } else {result["rejected"]="No interactive illustration"}
            }
            if let run=input["preview"] as? String {
                if !chat.viewChatPreview(run) {result["rejected"]="No such chat preview in this project"}
                else {try await Task.sleep(nanoseconds:1_300_000_000)}
            }
            if let value = input["quality"] as? String, let quality = ChatQuality(rawValue:value) {
                if chat.running { result["rejected"]="Wait for the current task to finish" }
                else { UserDefaults.standard.set(quality.rawValue,forKey:ChatQuality.key) }
            }
            if let value = input["engine"] as? String, let engine = ChatDestination(rawValue:value) {
                if chat.running { result["rejected"]="Wait for the current task to finish" }
                else { UserDefaults.standard.set(engine.rawValue,forKey:ChatDestination.providerKey) }
            }
            let chosen = UserDefaults.standard.string(forKey:ChatDestination.providerKey) ?? "codex"
            let testProvider = CADChatProvider(rawValue:chosen) ?? .codex
            if let enabled = input["parallel_design"] as? Bool {
                if !chat.setParallelDesign(enabled) { result["rejected"]="Unavailable in this conversation" }
            }
            if let name=input["mode"] as? String, let mode=ConversationMode(rawValue:name) {
                if !chat.setMode(mode) {result["rejected"]="Busy or paused chat"}
            } else if let x=input["pick_x"] as? Double, let y=input["pick_y"] as? Double {
                if let view=partView(host), (0...1).contains(x), (0...1).contains(y),
                   !chat.running, workspace.page == .design, !workspace.drawingMode {
                    let local=NSPoint(x:x*view.bounds.width,y:(view.isFlipped ? y : 1-y)*view.bounds.height)
                    let point=view.convert(local,to:nil)
                    for kind:NSEvent.EventType in [.leftMouseDown,.leftMouseUp] {
                        guard let event=NSEvent.mouseEvent(with:kind,location:point,modifierFlags:[],
                            timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:win.windowNumber,
                            context:nil,eventNumber:1,clickCount:1,pressure:1) else {continue}
                        if kind == .leftMouseDown { view.mouseDown(with:event) }
                        else { view.mouseUp(with:event) }
                    }
                } else { result["rejected"]="Parts canvas unavailable or point outside view" }
            } else if let open=input["open"] as? String {
                let key=CADProjectKey(project:open,branch:input["branch"] as? String ?? "main")
                chat.refreshLibrary()
                if chat.running || !chat.draft.isEmpty || !chat.history.queue.isEmpty ||
                   !chat.projects.contains(where:{$0.id == key}) {
                    result["rejected"]="Missing project, busy or draft present"
                } else {
                    workspace.page = .design
                    chat.openProject(key)
                    workspace.navigate(.parts)
                }
            } else if let action=input["advance"] as? String,let task=IntakeTask(rawValue:action) {
                if input["project"] as? String != chat.history.project ||
                    (task == .draft && workspace.panel != .design) ||
                    !chat.advance(task,provider:testProvider,model:"",version:input["version"] as? Int) {
                    result["rejected"]="Review changed, wrong panel or busy"
                }
            } else if let text=input["text"] as? String {
                if chat.running || !chat.draft.isEmpty || !chat.history.queue.isEmpty {
                    result["rejected"]="Busy or draft present"
                } else if let prompt=input["answer"] as? String {
                    if chat.history.questions?.first?.prompt == prompt {
                        chat.setQuestionAnswer(CADQuestionAnswer(choice:.custom,custom:text),at:0)
                        chat.submitDesignAnswers(provider:testProvider,model:"")
                    } else { result["rejected"]="Question changed" }
                } else {
                    chat.draft=text
                    chat.send(provider:testProvider,model:"",viewing:chat.history.viewedRun)
                }
            }
            if let name=input["capture"] as? String, name.range(of:"^[a-z0-9_-]{1,48}$",options:.regularExpression) != nil {
                result["savedTopics"]=ProjectThreads(chat.history).topics.map(\.id)
                result["customChats"]=chat.history.conversations.map { ["id":$0.id,"name":$0.name] }
                if let sheet=win.attachedSheet?.contentView {
                    sheet.layoutSubtreeIfNeeded()
                    // AVKit draws a separate video layer absent from cacheDisplay.
                    if let video=videoView(sheet), let player=video.player {
                        let seconds=player.currentTime().seconds
                        if seconds.isFinite {result["videoSeconds"]=seconds}
                        result["videoReady"]=video.isReadyForDisplay
                        result["videoRate"]=player.rate
                    }
                    let file=output.appendingPathComponent(name+"-sheet.png")
                    if let web=webView(sheet),let snapshot=try? await web.takeSnapshot(configuration:nil),
                       let data=snapshot.tiffRepresentation,let bitmap=NSBitmapImageRep(data:data) {
                        try bitmap.representation(using:.png,properties:[:])!.write(to:file)
                    } else if let bitmap=sheet.bitmapImageRepForCachingDisplay(in:sheet.bounds) {
                        sheet.cacheDisplay(in:sheet.bounds,to:bitmap)
                        try bitmap.representation(using:.png,properties:[:])!.write(to:file)
                    }
                }
                if let bmp=await snapshot(host,workspace:workspace) {
                    try bmp.representation(using:.png,properties:[:])!.write(to:output.appendingPathComponent(name+".png"))
                }
                if let view=partView(host),let tiff=view.snapshot().tiffRepresentation,let bmp=NSBitmapImageRep(data:tiff) {
                    try bmp.representation(using:.png,properties:[:])!.write(to:output.appendingPathComponent(name+"-cad.png"))
                }
            }
            result["markupPinned"] = chat.pinnedSketch != nil
            result["markupMessages"] = chat.history.messages.filter { $0.sketch != nil }.count
            if workspace.drawingMode { result["pinNextMarkup"] = workspace.sketchPad?.pinForFollowUps }
            if let field=inputField(host) {
                result["composerWidth"]=Int(field.enclosingScrollView?.bounds.width ?? 0)
                result["composerFocused"]=win.firstResponder === field
                result["draftBytes"]=field.string.utf8.count
            }
            if let view = transcript(host) {
                if let copy = input["select_chat"] as? Bool, copy {
                    guard win.makeFirstResponder(view) else {throw CocoaError(.coderInvalidValue)}
                    view.selectAll(nil)
                    view.copy(nil)
                    result["selectedLength"]=view.selectedRange().length
                }
                let visible = view.subviews.filter {
                    $0.accessibilityIdentifier()=="copy-message" && $0.frame.intersects(view.visibleRect)
                }
                if let button = visible.last {
                    let p = button.convert(NSPoint(x:button.bounds.midX,y:button.bounds.midY),to:host)
                    result["copyPoint"] = [p.x,host.isFlipped ? p.y : host.bounds.height-p.y]
                }
                result["outputActions"]=view.rows.compactMap { $0.button == nil ? nil : $0.buttonID }
                result["transcriptAuthors"]=view.rows.map(\.author)
                result["inlineVisuals"]=view.rows.compactMap { $0.visual?.identifier }
                result["visualRects"]=view.subviews.compactMap { panel -> [String:Any]? in
                    guard let id = panel.identifier?.rawValue, id.hasPrefix("chat-inline-") else { return nil }
                    let rect = panel.convert(panel.bounds,to:host)
                    return ["id":id,"x":rect.minX,"y":host.isFlipped ? rect.minY : host.bounds.height-rect.maxY,
                            "w":rect.width,"h":rect.height]
                }
                result["expandedVisual"]=workspace.enlargedVisual != nil
                result["transcriptCount"]=view.rows.count
                result["transcriptEndGap"]=Int(view.bounds.maxY - view.visibleRect.maxY)
                result["fileActions"]=view.subviews.compactMap { button -> String? in
                    let id = button.accessibilityIdentifier()
                    return id.hasPrefix("chat-") ? id : nil
                }
                result["copyCount"]=view.subviews.filter{$0.accessibilityIdentifier()=="copy-message"}.count
            }
            if let copied = OutpaceClipboard.board.string(forType:.string) {
                result["clipboardHash"]=SHA256.hash(data:Data(copied.utf8)).map{String(format:"%02x",$0)}.joined()
                result["clipboardBytes"]=copied.utf8.count
            }
            result["allMessages"]=workspace.allMessages
            result["filesOnly"]=workspace.chatView == .files
            result["exports"]=chat.history.messages.compactMap(\.manufacturing).count
            result["selectedPart"]=workspace.sketchReview?.part
            result["versions"]=ChatWorkspace.versions(workspace.sketchReview?.options ?? [], key:chat.history.key).count
            result["topic"]=chat.topic
            result["topicMessages"]=chat.history.messages.filter { $0.topicID == chat.topic }.count
            result["research"] = UserDefaults.standard.object(forKey:"outpaceResearch") as? Bool != false
            result["quality"]=ChatQuality.current.rawValue
            result["engine"]=testProvider.rawValue
            result["allowance"]=chat.allowance[testProvider.rawValue]?.summary ?? ""
            result["mode"]=chat.history.mode.rawValue
            result["parallel_design"]=chat.history.permitsTeam
            result["visibleCAD"]=partView(host) != nil
            result["linked"]=chat.history.agentLink != nil
            result["liveReply"]=chat.canSteer
            result["pendingReplies"]=chat.history.queue.count
            let research = chat.history.messages.compactMap(\.research)
            result["findings"]=research.count
            result["decisions"]=research.filter { !$0.choices.isEmpty }.count
            result["referenceImages"]=research.filter { $0.jpeg != nil }.count
            result["missingImages"]=research.filter { $0.unavailable == true }.count
            result["visuals"]=chat.history.messages.filter{$0.visual != nil}.count
            result["project"]=chat.history.project
            result["running"]=chat.running
            result["status"]=chat.status
            result["error"]=chat.error
            result["turn"]=chat.history.turn
            result["question"]=chat.history.questionText
            result["messages"]=chat.history.messages.count
            result["designKind"]=chat.history.designLink?.kind.rawValue
            result["designParent"]=chat.history.designLink?.project
            result["sourceRun"]=chat.history.designLink?.run
            result["viewedRun"]=chat.history.viewedRun
            result["completed"]=chat.progress.completed
            result["activity_steps"]=chat.progress.activity?.count
            result["failed"]=chat.progress.failed
            result["visible"]=displayed && win.isVisible
            if let sheet=win.attachedSheet?.contentView {
                result["sheetWidth"]=Int(sheet.bounds.width)
                result["sheetHeight"]=Int(sheet.bounds.height)
            }
            result["uptime"]=recording.clock
            result["stepID"]=workspace.assemblyID
            result["opening"]=workspace.openingTitle
            result["fileError"]=workspace.problem
            result["panel"]=workspace.panel?.id
            result["details"]=workspace.details
            result["drawing"]=workspace.drawingMode
            result["inspectingSTEP"]=workspace.inspectingSTEP
            result["options"]=chat.history.options.count
            result["applied"]=chat.history.applied
            result["revision"]=chat.history.revision
            let bytes=try JSONSerialization.data(withJSONObject:result)
            print("OUTPACE_REPLY "+String(decoding:bytes,as:UTF8.self))
            fflush(stdout)
        }
        if !displayed {exit(0)}
    }
}
