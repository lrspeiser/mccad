// Build with Sources/DesignStudio.swift. Read a finished thread using the app's actual
// MCP client. Check the top-view marker locally without sending a model another turn.
import AppKit
import WebKit

enum AppPaths {
    static var engine:URL { URL(fileURLWithPath:CommandLine.arguments[1]).appendingPathComponent("Contents/Resources/Engine") }
    static var workspace:URL { FileManager.default.temporaryDirectory }
}

@main @MainActor final class StudioTest:NSObject, WKNavigationDelegate {
    let bridge=DesignStudio.Bridge()
    let page:WKWebView
    static var running:StudioTest?
    static func main(){
        guard CommandLine.arguments.count==4 else { fatalError("Supply the app, thread and PNG path") }
        _=NSApplication.shared
        running=StudioTest()
        DispatchQueue.main.asyncAfter(deadline:.now()+45){ fputs("Studio timed out\n",stderr);exit(1) }
        NSApp.run()
    }
    override init(){
        let config=WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(bridge,name:"studio")
        let thread=CommandLine.arguments[2]
        precondition(thread.range(of:"^[A-Za-z0-9_-]{1,64}$",options:.regularExpression) != nil)
        config.userContentController.addUserScript(WKUserScript(source:"localStorage.setItem('studio.last','\(thread)')",injectionTime:.atDocumentStart,forMainFrameOnly:true))
        page=WKWebView(frame:NSRect(x:0,y:0,width:1360,height:865),configuration:config)
        super.init()
        page.navigationDelegate=self
        bridge.page=page
        bridge.executableURL=URL(fileURLWithPath:CommandLine.arguments[1]).appendingPathComponent("Contents/MacOS/McCAD")
        let root=AppPaths.engine.appendingPathComponent("mccad")
        page.loadFileURL(root.appendingPathComponent("studio/studio.html"),allowingReadAccessTo:root)
    }
    func webView(_ webView: WKWebView,didFinish navigation: WKNavigation!){ check() }
    func check(){
        page.evaluateJavaScript("""
        (()=>{
            if(loading)return 'pending';
            if(!current())return 'No active design '+thread+' '+$('notice').textContent;
            document.querySelector('[data-view="top"]').click();
            const b=boxes.find(o=>o.id==='battery case');
            const stage=$('drawing').getBoundingClientRect();
            const fire=(name,id,x,y)=>$('drawing').dispatchEvent(new PointerEvent(name,{
               pointerId:id,button:0,bubbles:true,clientX:stage.left+x/840*stage.width,clientY:stage.top+y/840*stage.height
            }));
            for(let i=0;i<=44;i++){
               const angle=i*2*Math.PI/44;
               const x=(b.x+b.u)/2+.46*(b.u-b.x)*Math.cos(angle);
               const y=(b.y+b.v)/2+.46*(b.v-b.y)*Math.sin(angle);
               fire(!i?'pointerdown':i===44?'pointerup':'pointermove',76,x,y);
               fire('pointermove',79,0,0);fire('pointerup',79,0,0);fire('pointercancel',79,0,0)
            }
            if(pen||ink.length!==1||ink[0].points.length!==45||ink[0].points.some(p=>p[0]===0))return 'Second pointer leaked into marker';
            if(!ink[0].targets.includes('battery case')||!$('marks').children.length||$('send').disabled)return 'Marker failed';
            if((!data.top&&document.querySelectorAll('.layer').length!==5)||!current().receipt||!$('history').children.length)return 'Missing CAD, export or chat';
            const marked=document.querySelector('[data-mark]');
            if(marked){
               $('clear').click();marked.click();
               if(!draft()||!ink[0]?.preview||draft().key!==ink[0].preview||!$('marks').children.length)return 'Preview not restored';
               $('clear').click();
               if(draft()||ink.length||!current())return 'Live view not restored'
            }
            return 'ready'
        })()
        """){ result,error in
            if let error {print(error);exit(1)}
            if (result as? String)=="pending"{DispatchQueue.main.asyncAfter(deadline:.now()+0.4){ self.check() };return}
            guard (result as? String)=="ready" else {print(result ?? "No result");exit(1)}
            DispatchQueue.main.asyncAfter(deadline:.now()+0.4){
                let config=WKSnapshotConfiguration()
                config.snapshotWidth=1360
                self.page.takeSnapshot(with:config){image,error in
                    guard let cg=image?.cgImage(forProposedRect:nil,context:nil,hints:nil),
                          let png=NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:]) else {exit(1)}
                    do {try png.write(to:URL(fileURLWithPath:CommandLine.arguments[3]))} catch {print(error);exit(1)}
                    print("Outpace history, top view, export and isolated pointer strokes verified.")
                    exit(0)
                }
            }
        }
    }
}
