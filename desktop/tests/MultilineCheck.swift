// Use the packaged form and WebKit's text insertion path with a private input string.
// The test bridge captures the outbound payload and never opens a chat.
import WebKit

@main @MainActor final class MultilineCheck: NSObject, WKScriptMessageHandlerWithReply {
    var submissions = [[String:Any]]()

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        if let body = message.body as? [String:Any], body["name"] as? String == "brief",
           let args = body["args"] as? [String:Any], let goals = args["goals"] as? [String:Any] {
            submissions.append(goals)
        }
        replyHandler([String:String](),nil)
    }

    static func main() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        Task {
            do { try await MultilineCheck().run(); exit(0) }
            catch { print("Multiline check failed",error); exit(1) }
        }
        NSApp.run()
    }

    func run() async throws {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.addScriptMessageHandler(self, contentWorld:.page, name:"goals")
        let web = WKWebView(frame:NSRect(x:0,y:0,width:1080,height:760),configuration:config)
        let file = URL(fileURLWithPath:CommandLine.arguments[1])
        web.loadFileURL(file,allowingReadAccessTo:file.deletingLastPathComponent())
        for _ in 0..<100 {
            try await Task.sleep(nanoseconds:100_000_000)
            if try await web.evaluateJavaScript("document.body?.dataset.ready === 'yes'") as? Bool == true { break }
        }
        let ok = try await web.evaluateJavaScript(#"""
        (() => {
          function insert(id, value) {
            const box = document.getElementById(id);
            box.focus();
            box.select();
            box.setRangeText(value,0,box.value.length,'end');
            box.dispatchEvent(new InputEvent('input',{inputType:'insertFromPaste',data:value,bubbles:true}));
            if (box.value !== value) throw Error(id+JSON.stringify(box.value));
          }
          const lines = 'First & second\n\n<End> "quote"';
          insert('mission',lines);
          insert('goal0',lines);
          insert('test0',lines);
          document.getElementById('down0').click();
          if(document.getElementById('test1').value !== lines) return false;
          insert('goal1', 'a'.repeat(225));
          document.getElementById('brief').click();
          if (!document.getElementById('error').innerText.includes('220')) return false;
          insert('goal1',lines);
          document.getElementById('brief').click();
          return true;
        })()
        """#)
        try await Task.sleep(nanoseconds:200_000_000)
        let lines = "First & second\n\n<End> \"quote\""
        guard ok as? Bool == true, submissions.count == 1, let goals = submissions.first,
              goals["mission"] as? String == lines, let rows = goals["objectives"] as? [[String:Any]],
              rows.count == 1, rows[0]["test"] as? String == lines, rows[0]["outcome"] as? String == lines
        else { throw CocoaError(.validationMissingMandatoryProperty) }
        print("Multiline insertion, reorder, overflow warning and submitted text passed.")
    }
}
