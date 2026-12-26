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
        try await sourceAndThreadChecks(dest)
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
    static func sourceAndThreadChecks(_ dest:URL) async throws {
        let userURL="https://github.com/example/project/tree/main/design"
        let other="https://github.com/example/other"
        precondition(ProjectConnections.directGitHubSource("Please use "+userURL)==userURL)
        precondition(ProjectConnections.directGitHubSource(other)==other)
        precondition(ProjectConnections.directGitHubSource(other+"/issues/17")==nil)
        precondition(ProjectConnections.directGitHubSource(other+"?token=123")==nil)
        precondition(ProjectConnections.directGitHubSource(other+" https://example.org")==nil)
        precondition(ProjectConnections.directGitHubSource(other+" "+userURL)==nil)
        let messages=[
            CADChatMessage(role:"user",text:"Use \(userURL)\n\nReference findings from Codex\n\(other)"),
            CADChatMessage(role:"assistant",text:"No connected sources. Try \(other)")]
        precondition(SourceReview.previousLink(messages) == userURL)
        precondition(SourceReview.previousLink(messages+[.init(role:"user",text:userURL+" "+other)]).isEmpty)
        precondition(SourceReview.requestsFiles("Try getting the files again"))
        precondition(SourceReview.requestsFiles("try gettign the files again, we updated the software to let you do it"))
        precondition(!SourceReview.requestsFiles("Don't get the files"))
        precondition(!SourceReview.requestsFiles("Can you make the handle easier to hold?"))
        var history=CADChatHistory()
        history.messages=messages
        let q=CADDesignQuestion(prompt:"Can you attach the source folder or ZIP?",suggestion:"Attach the files",alternatives:[])
        history.questions=[q]
        precondition(SourceReview.isAccessQuestion(q))
        precondition(SourceReview.blocked(history,in:"design"))
        let request=SourceReview(key:history.key,topic:"design",prompt:"Get the files",draft:"Get the files",link:userURL,question:q,fromComposer:true)
        precondition(request.current(history,topic:"design",draft:request.draft))
        precondition(!request.current(history,topic:"checks",draft:request.draft))
        precondition(!request.current(history,topic:"design",draft:"New draft"))
        precondition(request.matches([.init(source:"a",provider:"GitHub",label:"example/project/main/design",revision:"abc",file:false)]))
        precondition(!request.matches([.init(source:"a",provider:"GitHub",label:"example/project/main/design2",revision:"abc",file:false)]))
        history.branch="other"
        precondition(!request.current(history,topic:"design",draft:request.draft))
        history.messages.append(.init(role:"assistant",text:"Result",topic:"checks",postTurn:"test",purpose:"Check the travel."))
        precondition(history.purposeForThread("checks")=="Check the travel.")
        precondition(CheckSession(history,topic:"checks",run:nil)==nil)
        let work=WorkResult(tool:"preview_sweep",topic:"simulate",title:"Motion check",summary:"Check the slot",fields:[
            .init("Witness · Pair · 1","slider"),.init("Witness · Pair · 2","rail"),.init("Witness · At","12"),
            .init("Unit","mm"),.init("Witness · Pair first gap loss","2.5, 3")])
        history.messages.insert(.init(role:"assistant",text:"Review",topic:"simulate",work:work,workTurn:"test"),at:1)
        precondition(CheckSession(history,topic:"checks",run:nil)?.travel?.low==2.5)
        precondition(CheckSession(history,topic:"parts",run:nil)==nil)
        history.messages[1].cadRun="prior"
        precondition(CheckSession(history,topic:"checks",run:"next")==nil)
        if let path=ProcessInfo.processInfo.environment["OUTPACE_SAVED_TEST_CHAT"] {
            let saved=try JSONDecoder().decode(CADChatHistory.self,from:Data(contentsOf:URL(fileURLWithPath:path)))
            let topic="checks"
            guard let evidence=CheckSession(saved,topic:topic,run:saved.viewedRun) else {throw CocoaError(.fileReadCorruptFile)}
            let window=NSWindow(contentRect:NSRect(x:-4000,y:-4000,width:680,height:780),styleMask:[.borderless],backing:.buffered,defer:false)
            window.appearance=NSAppearance(named:.darkAqua)
            let view=NSHostingView(rootView:VStack(spacing:0) {
                CanvasTabs(model:"Shared CAD",topic:"Test results",detail:nil,current:.topic) {_ in}
                CheckSessionView(session:evidence,title:saved.titleForChat(topic),open:{_ in})
            }.foregroundStyle(.white).background(OutpacePalette.surface).preferredColorScheme(.dark))
            window.contentView=view
            window.orderBack(nil)
            try await Task.sleep(nanoseconds:600_000_000)
            view.layoutSubtreeIfNeeded()
            guard let bitmap=view.bitmapImageRepForCachingDisplay(in:view.bounds) else {throw CocoaError(.fileWriteUnknown)}
            view.cacheDisplay(in:view.bounds,to:bitmap)
            try bitmap.representation(using:.png,properties:[:])!.write(to:dest.appendingPathComponent("tests.png"))
            print("Saved chat session rendered",evidence.cases.count,"checks. Has a measured interval",evidence.travel != nil)
        }
    }
}
