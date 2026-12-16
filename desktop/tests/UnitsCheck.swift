// Offline regression. Compile with desktop/Sources/DisplayUnits.swift and pass
// the HTML returned by the viewer_goal_compare MCP tool, from any flow study.
import AppKit
import WebKit

@main @MainActor
enum UnitsCheck {
    static func main() async throws {
        _ = NSApplication.shared
        let input = CommandLine.arguments[1]
        let inches = DisplayUnits.imperial
        precondition(inches.input("50.8") == "2" && inches.canonical("2") == "50.8")
        precondition(inches.canonical("0.125") == "3.175")
        precondition(inches.canonical("1,25") == "31.75")
        precondition(inches.canonical("-2") == "-50.8")
        precondition(inches.canonical("") == "" && inches.input("") == "")
        precondition(DisplayUnits.metric.canonical("8.75") == "8.75")
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.addUserScript(inches.bootstrap)
        let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 790, height: 820), configuration: config)
        web.loadHTMLString(try String(contentsOfFile: input, encoding: .utf8), baseURL: nil)
        for _ in 0..<80 {
            try await Task.sleep(nanoseconds: 100_000_000)
            if try await web.evaluateJavaScript("document.querySelectorAll('article').length") as? Int == 2 { break }
        }
        let initial = try await web.evaluateJavaScript("window.outpaceUnits") as? String
        precondition(initial == "imperial")
        DisplayUnits.metric.apply(to: web)
        let result = try await web.evaluateJavaScript("""
        (() => {
          const check = (ok, detail) => { if(!ok) throw Error(detail) };
          check(window.outpaceUnits === 'metric' && !imperial, 'native switch');
          const views = ['concept', 'side', 'top'];
          const cards = () => [...document.querySelectorAll('article')];
          const identity = () => cards().map(el=>el.querySelector('select').value).join(',');
          const candidates = identity();
          const geometry = () => cards().map(el=>el.querySelector('svg').outerHTML).join('');
          const edit = (key,value) => { $(key).value=value; $(key).oninput() };
          edit('deck',110);
          edit('opening',565.15);
          const before = geometry();
          check(cards().length === 2 && before.includes('data-stage'), 'missing concept views');
          check(document.querySelectorAll('[data-opening]').length === 2, 'missing opening reference');
          $('imperial').click();
          check(geometry() === before, 'unit switch changed concept geometry');
          check($('opening').value === '22.25', 'incorrect inch conversion');
          edit('opening',30);
          for(const view of views) {
            $(view).click();
            check(geometry().includes('<svg') && !/NaN|Infinity/.test(geometry()), 'invalid diagram');
            check($('diagramLabel').hidden === (view === 'concept'), 'ambiguous diagram type');
            check(identity() === candidates, 'lost selection');
          }
          $('metric').click();
          check($('opening').value === '762' && $('deck').value === '110', 'lost edited values');
          for(let i=0;i<20;i++){ $('imperial').click(); $('metric').click() }
          check($('deck').value === '110', 'rounding drift');
          $('reset').click();
          for(const row of rows) {
            const pick = cards().map(el=>el.querySelector('select')).find(el=>[...el.options].some(o=>o.value===row.id&&!o.disabled));
            pick.value=row.id; pick.onchange();
            for(const view of views) {
              $(view).click();
              check(!/NaN|Infinity/.test(geometry()), 'bad finalist rendering');
            }
          }
          return rows.length;
        })()
        """)
        print("Passed units, all three views and \(result ?? "unknown") finalists")
    }
}
