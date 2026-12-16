import SwiftUI
import WebKit

/// All geometry, tool calls, and editable backing values stay in millimeters.
enum DisplayUnits: String, CaseIterable {
    case metric, imperial
    static let key = "outpaceDisplayUnits"
    static var preferred: Self { Self(rawValue: UserDefaults.standard.string(forKey: key) ?? "") ?? .metric }
    var symbol: String { self == .metric ? "mm" : "in" }
    var scale: Double { self == .metric ? 1 : 25.4 }
    func number(_ mm: Double) -> String {
        (mm / scale).formatted(.number.precision(.fractionLength(0...(self == .metric ? 4 : 5))))
    }
    func length(_ mm: Double) -> String { number(mm) + " " + symbol }
    func mass(_ kg: Double) -> String {
        let value = self == .metric ? kg : kg / 0.45359237
        return value.formatted(.number.precision(.fractionLength(0...3))) + (self == .metric ? " kg" : " lb")
    }
    func volume(_ mm3: Double) -> String {
        String(format: "%.5g", mm3 / (scale * scale * scale)) + " " + symbol + "³"
    }
    func sizes(_ values: [Double]) -> String { values.map(number).joined(separator: " × ") + " " + symbol }
    func input(_ raw: String) -> String {
        guard self == .imperial, let mm = Double(raw), mm.isFinite else { return raw }
        return (mm / scale).formatted(.number.locale(Locale(identifier:"en_US_POSIX")).grouping(.never).precision(.fractionLength(0...7)))
    }
    func canonical(_ raw: String) -> String {
        let text = raw.replacingOccurrences(of:",",with:".")
        guard self == .imperial, let value = Double(text), value.isFinite else { return text }
        // Decimal arithmetic keeps exact inch fractions on the CAD grid.
        if let n = Decimal(string:text,locale:Locale(identifier:"en_US_POSIX")), n.isFinite,
           !text.lowercased().contains("e") {
            return NSDecimalNumber(decimal: n * 254 / 10).stringValue
        }
        return String(value * scale)
    }
    var bootstrap: WKUserScript {
        WKUserScript(source:"window.outpaceUnits='\(rawValue)';",injectionTime:.atDocumentStart,forMainFrameOnly:true)
    }
    @MainActor func apply(to web: WKWebView) {
        web.evaluateJavaScript("window.outpaceUnits='\(rawValue)'; window.setOutpaceUnits?.(window.outpaceUnits)")
    }
}

// Retain partial typing (e.g. "1.") without round-tripping an unchanged value
// through the precision of a displayed inch label.
struct LengthField: View {
    let placeholder: String
    @Binding var mm: String
    @AppStorage(DisplayUnits.key) private var units = DisplayUnits.metric
    @State private var edit: String?
    @FocusState private var focused: Bool
    var body: some View {
        TextField(placeholder, text: Binding(
            get: { edit ?? units.input(mm) },
            set: { edit = $0; mm = units.canonical($0) }))
            .focused($focused)
            .onChange(of: focused) { _, active in if !active { edit = nil } }
            .onChange(of: units) { _, _ in edit = nil }
            .onChange(of: mm) { _, value in
                if let edit, units.canonical(edit) != value { self.edit = nil }
            }
    }
}

struct UnitsPicker: View {
    @AppStorage(DisplayUnits.key) private var units = DisplayUnits.metric
    var body: some View {
        Picker("Measurements", selection: $units) {
            Text("Metric (mm)").tag(DisplayUnits.metric)
            Text("Imperial (in)").tag(DisplayUnits.imperial)
        }
    }
}
