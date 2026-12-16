// Real Studio test user. Only interacts with the controls of a WebKit chat.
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
        // Optional reviewer for the follow-up.
        let reviewer=ProcessInfo.processInfo.environment["OUTPACE_TEST_REVIEWER"] ?? ""
        precondition(["","gpt","claude","gemini"].contains(reviewer))
        config.userContentController.addUserScript(WKUserScript(source:"localStorage.setItem('studio.last','\(thread)');window.testProvider='\(provider)';window.reviewer='\(reviewer)'",injectionTime:.atDocumentStart,forMainFrameOnly:true))
        let rect=NSRect(x:12,y:24,width:1380,height:880)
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
          const now=Date.now(),failure=$('notice').textContent,r=current(),t=last();
          if(failure||['cancelled','blocked'].includes(t?.status))return {...window.trial,error:failure||t.reply||t.status};
          if(!window.trial){
            if(data.turns?.length||!data.thread||!testProvider)return {error:'Needs a fresh conversation'};
            $('engine').value=testProvider;$('editEngine').value=reviewer;
            document.querySelector('[data-template="0"]').click();
            window.trial={thread,provider:testProvider,reviewer:reviewer||testProvider,start:now,first:$('message').value};
            $('send').click();
            return window.trial
          }
          const m=window.trial;
          delete m.frame;
          if(t&&t.status==='answered'&&data.turns.length===1&&!busy()&&r?.passed&&!m.circle){
             document.querySelector('[data-view="top"]').click();
             const canvas=$('drawing'),b=boxes.find(z=>z.id==='battery case'),rect=canvas.getBoundingClientRect();
             if(!b||$('pen').disabled)return {...m,error:'No battery to circle'};
             m.parent=r.id;
             m.from=[r.parameters.battery_x,r.parameters.battery_y];
             m.oldGap=r.plan.checks.find(c=>c.name==='Battery service corridor').value;
             for(let i=0;i<=74;i++){
               const a=2*Math.PI*i/74+.08;
               const x=(b.x+b.u)/2+(.54+.019*Math.sin(a*5))*(b.u-b.x)*Math.cos(a);
               const y=(b.y+b.v)/2+(.55+.02*Math.cos(a*3))*(b.v-b.y)*Math.sin(a);
               canvas.dispatchEvent(new PointerEvent(i===0?'pointerdown':i===74?'pointerup':'pointermove',{
                bubbles:true,button:0,pointerId:470,clientX:rect.left+rect.width*x/840,clientY:rect.top+rect.height*y/840
               }));
             }
             if(!ink[0]?.targets.includes('battery case')||!$('marks').children.length||$('moveChip').hidden)return {...m,error:'Marker failed'};
             $('moveChip').click();
             m.circle=Date.now();m.frame='circle';m.text=$('message').value;return m
          }
          if(m.circle&&!m.ask&&now-m.circle>400){
             m.ask=Date.now();$('send').click();return m
          }
          if(m.ask&&!m.choice&&!$('directions').hidden){
             m.choice=Date.now();m.frame='choice';return m
          }
          if(m.choice&&!m.send&&now-m.choice>550){
             const b=$('directions').querySelector('button');
             if(!b||!b.textContent.includes('center'))return {...m,error:'No center option'};
             m.send=Date.now();b.click();return m
          }
          if(m.ask&&!m.choice&&now-m.ask>5000)return {...m,error:'Missing direction clarification'};
          if(!m.send)return m;
          const q=draft();
          if(!m.preview&&q?.move&&$('translation')&&$('marks').children.length===0){
            m.preview=now;m.key=q.key;m.target=q.move.to;m.frame='preview';m.match=q.move;return m
          }
          if(!m.preview&&now-m.send>5000)return {...m,error:'No rendered move within five seconds'};
          if(r?.move&&r.parent===m.parent&&!m.checked){
            m.checked=now;m.revision=r.id;m.position=[r.parameters.battery_x,r.parameters.battery_y];
            m.distance=r.plan.checks.find(c=>c.name==='Battery translation');
            m.gap=r.plan.checks.find(c=>c.name==='Battery service corridor').value;
            m.frame='checked';
            if(!r.passed||!m.distance?.ok||Math.abs(m.distance.value-50.8)>.00001||!$('translation'))m.error='Motion checks failed';
            return m
          }
          if(r?.export?.status==='failed')return {...m,error:r.export.error};
          if(m.checked&&r.receipt&&!m.ready)m.ready=now;
          if(data.turns.length===2&&t.status==='answered'&&!m.review){
            m.review=now;m.frame='review';
            if(!t.reviewed||t.provider!==m.reviewer||!t.ink[0])m.error='Missing marker review';
            return m
          }
          if(m.review&&m.ready&&!exporting()){m.done=true;m.frame='verified'}
          return m
        })()
        """){result,error in
            guard let m=result as? [String:Any] else {print(error ?? "No timing" as Any);exit(1)}
            if m["waiting"] != nil {self.later();return}
            let data=try! JSONSerialization.data(withJSONObject:m,options:[.prettyPrinted,.sortedKeys])
            try! data.write(to:self.dest.appendingPathComponent("timing.json"),options:.atomic)
            if let reason=m["error"] { print(reason);exit(1) }
            guard let stamp=m["frame"] as? String else {
                self.later(m["ask"] != nil && m["preview"]==nil)
                return
            }
            let cfg=WKSnapshotConfiguration();cfg.snapshotWidth=1380
            self.page.takeSnapshot(with:cfg){image,error in
                let ts=Int(ceil(Date().timeIntervalSince1970*1000))
                guard let cg=image?.cgImage(forProposedRect:nil,context:nil,hints:nil),
                    let png=NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:]) else {print("Failed capture");exit(1)}
                try! png.write(to:self.dest.appendingPathComponent(stamp+".png"))
                try! String(ts).write(to:self.dest.appendingPathComponent(stamp+".ms"),atomically:true,encoding:.utf8)
                if m["done"] != nil{print("Reviewed and verified");exit(0)}
                self.later(true)
            }
        }
    }
    func later(_ fast:Bool=false){
        DispatchQueue.main.asyncAfter(deadline:.now()+(fast ? 0.019:0.13)){self.check()}
    }
}
