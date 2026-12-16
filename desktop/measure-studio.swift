// Build with desktop/Sources/DesignStudio.swift. This test user clicks only the two
// unchanged prompt templates and Send in the packaged Studio. Draws and undoes a stroke before each revision.
import AppKit
import WebKit

enum AppPaths {
    static var engine:URL { URL(fileURLWithPath:CommandLine.arguments[1]).appendingPathComponent("Contents/Resources/Engine") }
    static var workspace:URL { FileManager.default.temporaryDirectory }
}

@main @MainActor final class StudioTiming:NSObject,WKNavigationDelegate {
    let bridge=DesignStudio.Bridge()
    let page:WKWebView
    let window:NSWindow
    let dest=URL(fileURLWithPath:CommandLine.arguments[4])
    static var test:StudioTiming?
    static func main(){
        guard CommandLine.arguments.count==5 else {fatalError("Supply app, new thread name, gpt or claude, and empty output directory")}
        _=NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        test=StudioTiming()
        DispatchQueue.main.asyncAfter(deadline:.now()+2100){fputs("Studio timing timeout\n",stderr);exit(1)}
        NSApp.run()
    }
    override init(){
        let config=WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(bridge,name:"studio")
        let thread=CommandLine.arguments[2],provider=CommandLine.arguments[3]
        precondition(thread.range(of:"^[A-Za-z0-9_-]{1,64}$",options:.regularExpression) != nil)
        precondition(["gpt","claude"].contains(provider))
        // Optional, separate handoff check. Submit the stroke and request a review.
        let reviewer=ProcessInfo.processInfo.environment["OUTPACE_TEST_REVIEWER"] ?? ""
        precondition(["","gpt","claude","gemini"].contains(reviewer))
        config.userContentController.addUserScript(WKUserScript(source:"localStorage.setItem('studio.last','\(thread)');window.testProvider='\(provider)';window.reviewer='\(reviewer)'",injectionTime:.atDocumentStart,forMainFrameOnly:true))
        let rect=NSRect(x:12,y:24,width:1310,height:820)
        page=WKWebView(frame:rect,configuration:config)
        window=NSWindow(contentRect:rect,styleMask:[.titled,.closable,.resizable],backing:.buffered,defer:false)
        super.init()
        try! FileManager.default.createDirectory(at:dest,withIntermediateDirectories:true)
        precondition(!FileManager.default.fileExists(atPath:dest.appendingPathComponent("timing.json").path))
        page.navigationDelegate=self
        bridge.page=page
        bridge.executableURL=URL(fileURLWithPath:CommandLine.arguments[1]).appendingPathComponent("Contents/MacOS/McCAD")
        let root=AppPaths.engine.appendingPathComponent("mccad")
        window.title="Outpace • KitBot trial • \(provider)"
        window.contentView=page
        window.orderBack(nil)
        page.loadFileURL(root.appendingPathComponent("studio/studio.html"),allowingReadAccessTo:root)
    }
    func webView(_ webView:WKWebView,didFinish navigation:WKNavigation!){check()}
    func check(){
        page.evaluateJavaScript("""
        (()=>{
          if(loading)return {waiting:true};
          const now=()=>Date.now(), failure=$('notice').textContent;
          if(!window.trial){
            if(data.turns?.length||!data.thread||!testProvider||failure)return {error:failure||'Needs a new conversation'};
            window.trial={thread,provider:testProvider,sent:[],events:[],early:[],seen:[],received:[],steps:[]};
            $('engine').value=testProvider;
            $('editEngine').value=reviewer
          }
          const m=window.trial;
          const sendTemplate=i=>{
            document.querySelector('[data-template="'+i+'"]').click();
            const text=$('message').value;
            m.sent.push({at:now(),queued:$('send').textContent.includes('Queue'),text});
            $('send').click()
          };
          if(!m.sent.length)sendTemplate(0);
          const r=current(),a=last(),marks=!$('pen').disabled&&!$('send').disabled;
          const i=m.sent.length-1,q=draft(),dt=now()-m.sent[i].at;
          const e=m.early[i]??={};
          if(q?.provisional&&q.parameters.vendor===(i?'rev':'x2i')&&$('parts').children.length&&document.querySelectorAll('.layer').length===5&&!$('pen').disabled){
            const target=i?'module-2':'battery case',b=boxes.find(z=>z.id===target);
            if(!e.visibleAt){
              Object.assign(e,{visibleAt:now(),key:q.key,target,vendor:q.parameters.vendor,button:$('send').textContent});
            }else if(!e.finished&&dt<4900&&b){
              const canvas=$('drawing'),rect=canvas.getBoundingClientRect();
              const fire=(name,t)=>{
                const a=t*2*Math.PI;
                canvas.dispatchEvent(new PointerEvent(name,{bubbles:true,button:0,pointerId:88,
                  clientX:rect.left+rect.width*((b.x+b.u)/2+.485*(b.u-b.x)*Math.cos(a))/840,
                  clientY:rect.top+rect.height*((b.y+b.v)/2+.48*(b.v-b.y)*Math.sin(a))/840}))
              };
              if(!e.inkAt){
                fire('pointerdown',0);fire('pointermove',.025);
                if(ink[0]?.preview===e.key&&ink[0].targets.includes(target)&&$('marks').children.length){
                   e.inkAt=now();e.progress=.025
                }else m.error='No visible marker on '+target
              }else{
                const t=Math.min(1,.025+(now()-e.inkAt)/1050);
                for(let j=e.progress+.014;j<t;j+=.014)fire('pointermove',j);
                e.progress=t;fire(t===1?'pointerup':'pointermove',t);
                if(t===1){e.finished=now();e.targets=ink[0].targets;e.points=ink[0].points.length}
              }
            }
          }
          if(reviewer&&i===0&&e.finished&&dt>=1550){
            const text='I circled the battery on the first preview. Compare that position with the latest checked design. How far did it move, and is the bottom removal path clear now? Review only, no edits or exports.';
            $('message').value=text;
            m.sent.push({at:now(),queued:$('send').textContent.includes('Queue'),text});
            $('send').click()
          }
          if(!reviewer&&dt>=5100&&!e.undoAt){
            if(!e.finished)m.error='Did not get a markable preview within five seconds';
            else{$('undo').click();e.undoAt=now();if(ink.length)m.error='Undo failed'}
          }
          if(failure||a?.status==='blocked'||a?.status==='cancelled')m.error=failure||a.reply||a.status;
          if(a&&a.id!==m.last){m.last=a.id;m.events.push({at:now(),turn:data.turns.length,provider:a.provider})}
          for(const [i,t] of data.turns.entries()){
            if(t.status==='answered'&&!m.received[i])m.received[i]={at:now(),seconds:t.seconds,queue:t.queued_at?t.started-t.queued_at:0,started:t.started};
          }
          if(!draft()&&r&&!m.seen.some(v=>v.id===r.id)&&$('parts').children.length){
             const entry={at:now(),id:r.id,vendor:r.parameters.vendor,passed:r.passed,controls:marks,button:$('send').textContent};
             m.seen.push(entry);
          }
          for(const v of data.revisions){
             if(v.export?.status==='failed')m.error=v.export.error;
             if(v.receipt&&!m.steps.some(e=>e.id===v.id))m.steps.push({at:now(),id:v.id,solids:v.receipt.solids,job:v.export});
          }
          if(!reviewer&&!draft()&&e.undoAt&&r?.passed&&r.parameters.vendor==='x2i'&&m.sent.length===1&&marks)sendTemplate(1);
          if(a?.status==='answered'&&!busy()&&!exporting()&&!data.queued){
            if(m.received.length===2&&m.steps.length>=(reviewer?1:2)){
              if(reviewer&&(a.provider!==reviewer||a.ink[0]?.preview!==m.early[0].key||!a.ink[0].targets.includes('battery case')))m.error='Handoff failed';
              else m.done=true
            }
            else if(!m.done)m.error='Turn ended without a verified export';
          }
          return m
        })()
        """){result,error in
            guard let m=result as? [String:Any] else {print(error ?? "No timing" as Any);exit(1)}
            if m["waiting"] != nil {self.later();return}
            let data=try! JSONSerialization.data(withJSONObject:m,options:[.prettyPrinted,.sortedKeys])
            try! data.write(to:self.dest.appendingPathComponent("timing.json"),options:.atomic)
            if let reason=m["error"] { print(reason);exit(1) }
            let seen=m["seen"] as? [[String:Any]] ?? []
            let done=m["done"] != nil
            let stem=done ? "verified" : "r\(seen.count)"
            let url=self.dest.appendingPathComponent(stem+".png")
            let sent=m["sent"] as! [[String:Any]]
            let at=sent.last!["at"] as! Double
            let elapsed=Date().timeIntervalSince1970*1000-at
            let capture=elapsed<5050
            let revision = !seen.isEmpty && !FileManager.default.fileExists(atPath:url.path)
            if capture || revision {
                let config=WKSnapshotConfiguration();config.snapshotWidth=1310
                self.page.takeSnapshot(with:config){image,error in
                    let ms=Int(ceil(Date().timeIntervalSince1970*1000-at))
                    guard let cg=image?.cgImage(forProposedRect:nil,context:nil,hints:nil) else {print(error ?? "No image" as Any);exit(1)}
                    let pixels=NSBitmapImageRep(cgImage:cg)
                    if capture {
                        let path=self.dest.appendingPathComponent("e\(sent.count-1)-\(ms).jpg")
                        try! pixels.representation(using:.jpeg,properties:[.compressionFactor:0.9])!.write(to:path)
                    }
                    if !revision { self.later(fast:true);return }
                    try! pixels.representation(using:.png,properties:[:])!.write(to:url)
                    let receipt=url.deletingPathExtension().appendingPathExtension("time")
                    try! String(Date().timeIntervalSince1970).write(to:receipt,atomically:true,encoding:.utf8)
                    if done { print("Both verified");exit(0) }
                    self.later()
                }
            } else { self.later() }
        }
    }
    func later(fast:Bool=false){DispatchQueue.main.asyncAfter(deadline:.now()+(fast ? 0.045:0.11)){self.check()}}
}
