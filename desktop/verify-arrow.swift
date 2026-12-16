// Build with swiftc -parse-as-library. Verify the offline circle and arrow demo in WebKit.
import AppKit
import WebKit

@main @MainActor final class ArrowReplayTest:NSObject,WKNavigationDelegate {
    let page=WKWebView(frame:NSRect(x:0,y:0,width:1600,height:951))
    static var test:ArrowReplayTest?
    let dest=URL(fileURLWithPath:CommandLine.arguments[2])
    static func main(){
        guard CommandLine.arguments.count==3 else {fatalError("Supply Outpace.app and a fresh screenshot folder")}
        _=NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        test=ArrowReplayTest()
        DispatchQueue.main.asyncAfter(deadline:.now()+45){exit(1)}
        NSApp.run()
    }
    override init(){
        super.init()
        try! FileManager.default.createDirectory(at:dest,withIntermediateDirectories:true)
        page.navigationDelegate=self
        let url=URL(fileURLWithPath:CommandLine.arguments[1]).appendingPathComponent("Contents/Resources/Engine/mccad/studio/arrow-recorded.html")
        page.loadFileURL(url,allowingReadAccessTo:url)
    }
    func webView(_ view:WKWebView,didFinish navigation:WKNavigation!){verify(0)}
    func verify(_ i:Int){
        if i>=12{print("Verified all 12 views.");exit(0)}
        page.evaluateJavaScript("""
        (()=>{document.querySelectorAll('#tabs button')[\(i/3)].click();
              document.querySelectorAll('#stages button')[\(i%3)].click();
              return document.querySelector('#when').textContent})()
        """){value,error in
            guard let label=value as? String else {print(error ?? "Navigation failed" as Any);exit(1)}
            DispatchQueue.main.asyncAfter(deadline:.now()+0.24){
                self.page.evaluateJavaScript("[...document.querySelectorAll('.frame img')].every(img=>img.complete && img.naturalWidth>1100)"){loaded,_ in
                    guard loaded as? Bool==true else{print("Missing frame");exit(1)}
                    let cfg=WKSnapshotConfiguration();cfg.snapshotWidth=1600
                    self.page.takeSnapshot(with:cfg){image,error in
                        guard let cg=image?.cgImage(forProposedRect:nil,context:nil,hints:nil),
                            let png=NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:]) else {exit(1)}
                        print(i,label)
                        try! png.write(to:self.dest.appendingPathComponent("arrow-\(i).png"))
                        self.verify(i+1)
                    }
                }
            }
        }
    }
}
