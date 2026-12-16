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
        guard CommandLine.arguments.count==5 else {fatalError("Supply app, marker test case, distance and empty capture directory")}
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
        let testCase=CommandLine.arguments[2]
        precondition(["light","diagonal","wheel","custom","explore"].contains(testCase))
        let distance=Double(CommandLine.arguments[3])!
        config.userContentController.addUserScript(WKUserScript(source:"window.targetCase='\(testCase)';window.dragMM=\(distance);",injectionTime:.atDocumentStart,forMainFrameOnly:true))
        let compact = ProcessInfo.processInfo.environment["OUTPACE_TEST_COMPACT"]=="1"
        let rect=NSRect(x:12,y:24,width:compact ? 970:1390,height:compact ? 670:900)
        page=WKWebView(frame:rect,configuration:config)
        window=NSWindow(contentRect:rect,styleMask:[.titled,.closable,.resizable],backing:.buffered,defer:false)
        super.init()
        try! FileManager.default.createDirectory(at:dest,withIntermediateDirectories:true)
        precondition(!FileManager.default.fileExists(atPath:dest.appendingPathComponent("timing.json").path))
        page.navigationDelegate=self
        bridge.page=page
        bridge.executableURL=URL(fileURLWithPath:CommandLine.arguments[1]).appendingPathComponent("Contents/MacOS/McCAD")
        let root=AppPaths.engine.appendingPathComponent("mccad")
        window.title="Outpace • KitBot trial • \(testCase)"
        window.contentView=page
        window.orderBack(nil)
        page.loadFileURL(root.appendingPathComponent("studio/studio.html"),allowingReadAccessTo:root)
    }
    func webView(_ webView:WKWebView,didFinish navigation:WKNavigation!){check()}
    func check(){
        page.evaluateJavaScript("""
        (()=>{
          if(document.getElementById('arrowBoard')){
             if(loading)return {waiting:true};
             document.getElementById('arrowBoard').click();return {navigating:true}
          }
          if(typeof scene==='undefined')return {error:'No assembly editor'};
          const now=Date.now(),failure=$('failure').textContent;
          if(!window.trial)window.trial={test:targetCase,start:now};
          const m=window.trial;delete m.frame;
          if(failure&&!m.error){m.error=failure;m.frame='failure';return m}
          if(locked)return m;
          if(!m.open){
             m.open=now;
             if(targetCase==='custom'){
                $('sample').click();
             }else $('startKit').click();
             return m
          }
          if(!scene)return m;
          if(!m.loaded){
             if(targetCase==='custom')document.querySelector('[data-view="front"]').click();
             m.loaded=now;m.thread=thread;m.total=scene.items.length;m.frame='source';return m
          }
          const canvas=$('ink'),rect=canvas.getBoundingClientRect();
          const fire=(kind,x,y)=>{
             canvas.dispatchEvent(new PointerEvent(kind,{bubbles:true,pointerId:91,button:0,
               clientX:rect.left+rect.width/2+Math.min(rect.width,rect.height)*(x-500)/1000,clientY:rect.top+rect.height/2+Math.min(rect.width,rect.height)*(y-500)/1000}))
          };
          if(targetCase==='explore'){
            const check=(ok,msg)=>{if(!ok)throw Error(msg)};
            const step=frame=>{m.frame=frame;m.phase=(m.phase||0)+1;return m};
            const drag=(x,y,u,v)=>{
              fire('pointerdown',x,y);
              for(let i=1;i<=8;i++)fire('pointermove',x+(u-x)*i/8,y+(v-y)*i/8);
              fire('pointerup',u,v)
            };
            const clickAt=point=>{const [x,y]=screen(point);fire('pointerdown',x,y);fire('pointerup',x,y)};
            const cards=()=>Array.from(document.querySelectorAll('#choices .card'));
            const pos=[15.875,-433.52];
            try{
              switch(m.phase||0){
                case 0:
                  check(mode==='view'&&$('view').getAttribute('aria-pressed')==='true','View must be the default');
                  clickAt(pos);
                  m.click=Date.now();return step('tap');
                case 1:
                  check(choice?.id==='1.22'&&pick.kind==='click'&&mode==='view','Click missed the wheel');
                  m.selected=choice.id;m.highlight=Date.now();
                  return step('selected');
                case 2:
                  drag(500,500,630,303);
                  check(view==='orbit'&&choice?.id===m.selected&&!draft,'Orbit lost selection or moved geometry');
                  m.orbit=plane;return step('orbit');
                case 3:
                  $('pan').click();const old=cam.x;
                  drag(460,380,520,420);check(old!==cam.x,'Pan did not change the camera');
                  $('view').click();$('plus').click();
                  return step('pan');
                case 4:
                  $('move').click();
                  const [ox,oy]=screen(project(choice.center));drag(ox,oy,ox+64,oy-26);
                  return step('drag');
                case 5:
                  check(draft?.target===m.selected&&draft.view==='orbit','No orbit preview');
                  m.shift=draft.delta;
                  m.depthError=dot(cross(...m.orbit),m.shift);
                  check(Math.abs(m.depthError)<.00001,'Depth changed');
                  return step('oblique');
                case 6:
                  $('clear').click();document.querySelector('[data-view="top"]').click();
                  $('lasso').click();
                  const [x,y]=screen([0,-433.5]),w=135000/cam.span,h=76000/cam.span;
                  for(let i=0;i<=90;i++){
                    const a=i*Math.PI/45;
                    fire(!i?'pointerdown':i===90?'pointerup':'pointermove',x+w*Math.cos(a),y+h*Math.sin(a))
                  }
                  m.circle=Date.now();return step('drawing');
                case 7:
                  m.names=cards().map(c=>c.innerText);
                  m.matched=hitKeys.size;
                  m.showing=cards().map(c=>c.dataset.id);
                  check(cards().length===5&&document.querySelectorAll('[data-pin]').length===5,'Expected five cards and pins');
                  check(m.matched>5&&!choice&&pick.ambiguous,'Ambiguous loop should not move automatically');
                  check(cards().every(c=>c.querySelector('img').naturalWidth>80),'Missing thumbnails');
                  check(cards()[4].getBoundingClientRect().bottom<=$('detail').getBoundingClientRect().bottom,'Fifth part clipped');
                  return step('lasso');
                case 8:
                  cards()[1].dispatchEvent(new MouseEvent('mouseenter'));
                  check(hover===m.showing[1],'Hover did not highlight the card');
                  return step('hover');
                case 9:
                  $('next').click();
                  check(cards().length&&cards().every(c=>!m.showing.includes(c.dataset.id)),'Pagination lost results');
                  return step('more');
                case 10:
                  $('prev').click();
                  if($('groups')){
                    $('groups').click();
                    check(cards().length&&cards()[0].innerText.includes('Group of'),'Missing parent assembly');
                    $('parts').click();
                  }
                  const pin=document.querySelectorAll('[data-pin]')[2];
                  for(const kind of ['pointerdown','pointerup'])pin.dispatchEvent(new PointerEvent(kind,{bubbles:true,pointerId:95,button:0,clientX:rect.left+10,clientY:rect.top+10}));
                  check(choice?.id===m.showing[2],'Pin did not select the matching part');
                  cards()[1].click();
                  check(choice?.id===m.showing[1]&&mode==='move','Wrong thumbnail selected');
                  m.chosen=choice.id;return step('chosen');
                case 11:
                  $('view').click();drag(530,530,424,378);
                  check(choice?.id===m.chosen&&mode==='view','Choice lost after orbit');
                  m.done=true;return step('inspect')
              }
            }catch(e){m.error=e.message;return step('failure')}
          }
          // Test-user screen coordinates, projected into the viewport. No part ID is supplied to Studio.
          let [cx,cy,rx,ry]=['light','diagonal'].includes(targetCase)?[-233,-525.6,41,28]:
            targetCase==='wheel'?[15.9,-433.5,15,57]:[5,34.8,2.6,1.22];
          const [x,y]=screen([cx,cy]),w=1000*rx/cam.span,h=1000*ry/cam.span;
          if(!m.circle){
             $('lasso').click();
             for(let i=0;i<=72;i++){
                const a=i*Math.PI/36+.08;
                fire(!i?'pointerdown':i===72?'pointerup':'pointermove',x+w*Math.cos(a)*(1+.026*Math.cos(4*a)),y+h*Math.sin(a)*(1+.033*Math.sin(3*a)))
             }
             m.circle=Date.now();return m
          }
          if(!m.hit){
             if(!choice){m.options=pick?.candidates;m.error='No single automatic selection';m.frame='ambiguous';return m}
             m.hit=now;m.part=choice.id;m.title=choice.name;m.frame='circle';m.center=choice.center;
             if(['light','diagonal'].includes(targetCase)&&choice.id!=='1.180'||targetCase==='wheel'&&choice.id!=='1.22')m.error='Unexpected selection';
             return m
          }
          const [ox,oy]=screen(project(m.center));
          const dx=targetCase==='diagonal'?-38000/cam.span:['light','custom'].includes(targetCase)?0:1000*dragMM/cam.span,dy=['light','diagonal','custom'].includes(targetCase)?-1000*dragMM/cam.span:0;
          if(!m.drag){
             fire('pointerdown',ox,oy);
             for(let i=1;i<=28;i++)fire('pointermove',ox+dx*i/28,oy+dy*i/28);
             m.drag=now;m.frame='arrow';return m
          }
          if(!m.release){
             m.release=Date.now();fire('pointerup',ox+dx,oy+dy);return m
          }
          if(!m.preview){
             if(!draft||draft.target!==m.part)return {...m,error:'No preview'};
             m.preview=now;m.distance=draft.distance;m.delta=draft.delta;m.target=draft.to;
             m.operation=draft.id;m.frame='preview';
             if(Math.abs(draft.distance-Math.hypot(dragMM,targetCase==='diagonal'?38:0))>1||draft.delta[targetCase==='custom'?1:2]!==0)m.error='Unexpected motion';
             return m
          }
          if(!m.apply){
             m.apply=Date.now();$('apply').click();return m
          }
          if(!scene.job||scene.job.id!==m.operation)return m;
          if(!m.checked&&scene.job.checks){
            m.checked=now;m.checks=scene.job.checks;m.frame='checks';return m
          }
          if(waiting())return m;
          if(scene.job.status!=='ready')return {...m,error:scene.job.error||scene.job.status,frame:'failure'};
          m.ready=now;m.revision=scene.revision;m.receipt=scene.job.receipt;
          m.done=true;m.frame='verified';return m
        })()
        """){result,error in
            guard let m=result as? [String:Any] else {print(error ?? "No timing" as Any);exit(1)}
            if m["navigating"] != nil{return}
            if m["waiting"] != nil {self.later();return}
            let data=try! JSONSerialization.data(withJSONObject:m,options:[.prettyPrinted,.sortedKeys])
            try! data.write(to:self.dest.appendingPathComponent("timing.json"),options:.atomic)
            if let reason=m["error"],m["frame"] == nil { print(reason);exit(1) }
            guard let stamp=m["frame"] as? String else {
                self.later(m["loaded"] != nil && m["preview"]==nil)
                return
            }
            let cfg=WKSnapshotConfiguration();cfg.snapshotWidth=NSNumber(value:Double(self.page.frame.width))
            self.page.takeSnapshot(with:cfg){image,error in
                let ts=Int(ceil(Date().timeIntervalSince1970*1000))
                guard let cg=image?.cgImage(forProposedRect:nil,context:nil,hints:nil),
                    let png=NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:]) else {print("Failed capture");exit(1)}
                try! png.write(to:self.dest.appendingPathComponent(stamp+".png"))
                try! String(ts).write(to:self.dest.appendingPathComponent(stamp+".ms"),atomically:true,encoding:.utf8)
                if let reason=m["error"] {print(reason);exit(1)}
                if m["done"] != nil{print("Studio test passed");exit(0)}
                self.later(true)
            }
        }
    }
    func later(_ fast:Bool=false){
        DispatchQueue.main.asyncAfter(deadline:.now()+(fast ? 0.019:0.13)){self.check()}
    }
}
