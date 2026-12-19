// Test-only bridge for installed_user_mcp.py. Uses the actual Outpace controls.
// There is no global keyboard input, clipboard editing or application launch.
import AppKit
import ApplicationServices

func reject(_ reason:String) -> Never {
    FileHandle.standardError.write(Data((reason + "\n").utf8))
    exit(1)
}

let apps = NSRunningApplication.runningApplications(withBundleIdentifier:"com.mccad.desktop")
guard apps.count == 1, let app = apps.first, app.bundleURL?.path == "/Applications/Outpace.app",
      AXIsProcessTrusted() else { reject("Expected one installed Outpace and Accessibility access.") }
let root = AXUIElementCreateApplication(app.processIdentifier)
func attribute(_ node:AXUIElement, _ key:String) -> CFTypeRef? {
    var result:CFTypeRef?
    guard AXUIElementCopyAttributeValue(node,key as CFString,&result) == .success else { return nil }
    return result
}

struct Controls {
    var inputs = [AXUIElement]()
    var send = [AXUIElement]()
    var blocked = false
    var queueing = false
    var topics = [String]()
    mutating func scan(_ node:AXUIElement, _ depth:Int) {
        guard depth < 40 else { return }
        let role = attribute(node,"AXRole") as? String ?? ""
        let id = attribute(node,"AXIdentifier") as? String ?? ""
        if role == "AXSheet" || role == "AXDialog" { blocked = true }
        if id == "cad-chat-queue" { queueing = true }
        if id == "cad-chat-input", role == "AXTextArea" { inputs.append(node) }
        if role == "AXButton", id.hasPrefix("cad-chat-send/") { send.append(node) }
        if id.hasPrefix("panel-") || id.hasPrefix("open-thread-") { topics.append(id) }
        for child in (attribute(node,"AXChildren") as? [AXUIElement]) ?? [] { scan(child,depth+1) }
    }
    init() {
        for window in (attribute(root,"AXWindows") as? [AXUIElement]) ?? [] { scan(window,0) }
    }
    func check(_ value:String, _ expected:String) -> (AXUIElement,AXUIElement) {
        guard !blocked, !queueing, inputs.count == 1, send.count == 1,
              attribute(send[0],"AXIdentifier") as? String == expected,
              attribute(inputs[0],"AXValue") as? String == value else {
            reject("The active design, composer or Send control changed. No message sent.")
        }
        return (inputs[0],send[0])
    }
}

let controls = Controls()
if CommandLine.arguments.count == 1 {
    var report: [String:Any] = ["topics":controls.topics, "inputs":controls.inputs.count,
                                "blocked":controls.blocked || controls.queueing, "queueing":controls.queueing, "capture":CGPreflightScreenCaptureAccess()]
    if CGPreflightScreenCaptureAccess(), controls.inputs.count == 1, !controls.blocked,
       let windows = CGWindowListCopyWindowInfo(.optionOnScreenOnly,kCGNullWindowID) as? [[String:Any]] {
        let owned = windows.filter { ($0[kCGWindowOwnerPID as String] as? Int32) == app.processIdentifier &&
                                    ($0[kCGWindowLayer as String] as? Int) == 0 }
        if owned.count == 1 { report["window"] = owned[0][kCGWindowNumber as String] as? Int }
    }
    if let button = controls.send.first { report["send"] = attribute(button,"AXIdentifier") as? String }
    if let input = controls.inputs.first { report["empty"] = attribute(input,"AXNumberOfCharacters") as? Int == 0 }
    let data = try JSONSerialization.data(withJSONObject:report)
    FileHandle.standardOutput.write(data)
} else if CommandLine.arguments[1] == "--show", CommandLine.arguments.count == 3 {
    _ = controls.check("",CommandLine.arguments[2])
    let raised = app.activate(options:[])
    print(raised ? "{\"shown\":true}" : "{\"shown\":false}")
} else {
    let expected = CommandLine.arguments[1]
    guard let text = String(data:FileHandle.standardInput.readDataToEndOfFile(),encoding:.utf8),
          text.utf8.count <= 4000, !text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else {
        reject("Expected a user message.")
    }
    let (input,_) = controls.check("",expected)
    guard AXUIElementSetAttributeValue(input,"AXSelectedText" as CFString,text as CFString) == .success
        else { reject("Unable to type into Outpace.") }
    for _ in 0..<15 {
        Thread.sleep(forTimeInterval:0.15)
        let (_,send) = Controls().check(text,expected)
        if attribute(send,"AXEnabled") as? Bool == true {
            let pressedAt = Date().timeIntervalSince1970
            guard AXUIElementPerformAction(send,"AXPress" as CFString) == .success else {
                reject("Could not press Send. Inspect the composer.")
            }
            print("{\"pressed\":true,\"pressedAt\":\(pressedAt)}")
            exit(0)
        }
    }
    reject("Send did not enable. Inspect the composer.")
}
