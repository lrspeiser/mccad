// Use the packaged form and WebKit's text insertion path with a private input string.
// The test bridge captures the outbound payload and never opens a chat.
import WebKit

@main @MainActor final class MultilineCheck: NSObject, WKScriptMessageHandlerWithReply {
    var submissions = [[String:Any]]()

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        guard let body = message.body as? [String:Any] else { replyHandler(nil,"Invalid payload"); return }
        if body["name"] as? String == "choose" {
            replyHandler(["file":"example.step"],nil)
            return
        }
        if body["name"] as? String == "review_step",
           let args = body["args"] as? [String:Any], let goals = args["goals"] as? [String:Any] {
            submissions.append(goals)
            // End at the bridge. No actual geometry or agent work in a paste test.
            replyHandler(nil,"Test complete")
            return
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
        let ready = try await web.evaluateJavaScript("document.body.dataset.ready === 'yes' && document.getElementById('inspect').disabled")
        guard ready as? Bool == true else { throw CocoaError(.fileReadCorruptFile) }
        _ = try await web.evaluateJavaScript("document.getElementById('choose').click()")
        for _ in 0..<50 {
            if try await web.evaluateJavaScript("!document.getElementById('inspect').disabled") as? Bool == true { break }
            try await Task.sleep(nanoseconds:50_000_000)
        }
        let ok = try await web.callAsyncJavaScript(#"""
          const criteria = document.getElementById('criteria');
          if (criteria) {
            if (criteria.open) return false;
            document.getElementById('customize').click();
          }
          if (document.getElementById('inspect').disabled) return false;
          async function submit() {
            document.getElementById('inspect').click();
            for (let i = 0; i < 50 && document.body.dataset.busy === 'true'; ++i)
              await new Promise(resolve => setTimeout(resolve, 20));
          }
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
          if (criteria && !document.getElementById('criteria').open) return false;
          insert('goal1', 'a'.repeat(225));
          await submit();
          if (!document.getElementById('error').innerText.includes('220')) return false;
          insert('goal1',lines);
          await submit();
          return true;
        """#,arguments:[:], in:nil, contentWorld:.page)
        try await Task.sleep(nanoseconds:200_000_000)
        let lines = "First & second\n\n<End> \"quote\""
        guard ok as? Bool == true, submissions.count == 1, let goals = submissions.first,
              goals["mission"] as? String == lines, let rows = goals["objectives"] as? [[String:Any]],
              rows.count == 1, rows[0]["test"] as? String == lines, rows[0]["outcome"] as? String == lines
        else { throw CocoaError(.validationMissingMandatoryProperty) }
        print("Multiline insertion, reorder, overflow warning and submitted text passed.")
    }
}
