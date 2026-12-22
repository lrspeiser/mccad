import SwiftUI
import AVKit
import Charts
import UniformTypeIdentifiers

enum AssemblyEvidence {
    static func folder(_ placement: JSONObject?) -> URL? {
        guard let thread = placement?["thread"] as? String,
              thread.wholeMatch(of: #/[A-Za-z0-9_-]{1,64}/#) != nil else {return nil}
        return DesignStudio.Bridge.storageLocation.appendingPathComponent("boards/" + thread)
    }

    static func attach(_ logs:[URL], to placement:JSONObject?) throws {
        guard let board = folder(placement), let sha=placement?["sha"] as? String,
              sha.wholeMatch(of: #/[0-9a-f]{64}/#) != nil, logs.count == 2 else {throw CocoaError(.fileReadCorruptFile)}
        let files = try logs.map { url -> Data in
            let values = try url.resourceValues(forKeys:[.fileSizeKey,.isRegularFileKey])
            guard values.isRegularFile == true, (values.fileSize ?? Int.max) <= 128*1024*1024 else {
                throw CocoaError(.fileReadTooLarge)
            }
            let data = try Data(contentsOf:url)
            guard data.starts(with:Data("WPILOG".utf8)) else {throw CocoaError(.fileReadCorruptFile)}
            return data
        }
        guard files[0] != files[1] else {throw CocoaError(.fileReadCorruptFile)}
        let parent = board.appendingPathComponent("simulation-inputs")
        let next = parent.appendingPathComponent(UUID().uuidString)
        let target = parent.appendingPathComponent(sha)
        let fm = FileManager.default
        try fm.createDirectory(at:next,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        defer {try? fm.removeItem(at:next)}
        for (data,name) in zip(files,["calibration","holdout"]) {
            try data.write(to:next.appendingPathComponent(name+".wpilog"),options:.atomic)
        }
        if fm.fileExists(atPath:target.path) {
            _ = try fm.replaceItemAt(target,withItemAt:next)
        } else {try fm.moveItem(at:next,to:target)}
    }

    @MainActor static func select(for chat:CADChatState) {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [UTType(filenameExtension:"wpilog") ?? .data]
        panel.allowsMultipleSelection = true
        panel.message = "Choose two matches for the same robot. For voltage tests each match checks the other. Motor tests fit the earlier filename. These replace this STEP’s attached logs."
        guard panel.runModal() == .OK else {return}
        let urls = panel.urls.sorted { $0.lastPathComponent.localizedStandardCompare($1.lastPathComponent) == .orderedAscending }
        let alert = NSAlert()
        do {
            try attach(urls,to:chat.placement)
            alert.messageText = "Two match logs attached locally"
            alert.informativeText = "First · " + urls[0].lastPathComponent + "\nSecond · " + urls[1].lastPathComponent + "\n\nAsk chat to simulate and check against these logs. Requires a matching telemetry profile."
        } catch {
            alert.messageText = "Couldn’t attach match logs"
            alert.informativeText = "Choose two different WPILOGs up to 128 MB each for an open STEP."
        }
        alert.runModal()
    }
}

struct SimulationReview: View {
    let work: WorkResult
    let placement: JSONObject?
    @Environment(\.dismiss) private var dismiss
    @State private var player: AVPlayer?
    struct Point:Identifiable {
        let id:Int, time:Double, speed:Double, series:String, segment:Int
    }
    @State private var points:[Point] = []

    private var location: URL? {
        guard let run=work.simulationRun, run.wholeMatch(of: #/[0-9a-f]{32}/#) != nil else {return nil}
        return AssemblyEvidence.folder(placement)?.appendingPathComponent("simulations/" + run)
    }
    private func load() {
        guard let directory=location else {return}
        let video=directory.appendingPathComponent("comparison.mp4")
        if FileManager.default.fileExists(atPath:video.path) {
            player=AVPlayer(url:video)
            player?.play()
        } else if let data=try? String(contentsOf:directory.appendingPathComponent("trace.csv"),encoding:.utf8) {
            var rows:[Point]=[]
            var lastTime=0.0, segment=0
            for line in data.split(separator:"\n").dropFirst().prefix(20_000) {
                let values=line.split(separator:",").compactMap {Double($0)}
                guard values.count == 5, values.allSatisfy(\.isFinite) else {continue}
                if values[0]-lastTime > 0.15 {segment+=1}
                lastTime=values[0]
                for (offset,label) in ["Measured","Predicted"].enumerated() {
                    rows.append(Point(id:rows.count,time:lastTime,speed:values[2+offset],series:label,segment:segment))
                }
            }
            points=rows
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Text(work.title).font(.title2.bold())
                Spacer()
                if let location,FileManager.default.fileExists(atPath:location.path) {
                    Button("Show files") {NSWorkspace.shared.open(location)}
                }
                Button("Done") {dismiss()}.keyboardShortcut(.cancelAction)
            }
            Text(work.summary).textSelection(.enabled)
            if work.title == "Brownout check", let location {
                BrownoutReview(directory:location)
            } else if let player {
                EvidencePlayer(player:player).frame(height:338)
            } else if !points.isEmpty {
                Chart(points) { p in
                    LineMark(x:.value("Log time",p.time),y:.value("Rotations/s",p.speed),
                             series:.value("Segment",p.series + String(p.segment)))
                        .foregroundStyle(by:.value("Speed",p.series))
                }.chartForegroundStyleScale(["Measured":Color.teal,"Predicted":Color.orange])
                    .chartXAxisLabel("Log time (s) · active samples only").chartYAxisLabel("Rotations/s").frame(height:260)
            } else {
                Text("The local evidence files are unavailable. The original measurements are below.").foregroundStyle(.secondary)
            }
            ScrollView {
                Grid(alignment:.leading,horizontalSpacing:16,verticalSpacing:6) {
                    ForEach(work.fields.indices,id:\.self) { index in
                        GridRow {
                            Text(work.fields[index].label).foregroundStyle(.secondary)
                            Text(work.fields[index].value).textSelection(.enabled)
                        }
                    }
                }.frame(maxWidth:.infinity,alignment:.leading)
            }
        }.padding(22).frame(width:780,height:660).onAppear(perform:load).onDisappear {player?.pause()}
    }
}

// Reference the native AVKit class directly so both optimized and standalone
// test executables link the player framework on their first playback.
private struct EvidencePlayer: NSViewRepresentable {
    let player: AVPlayer

    func makeNSView(context: Context) -> AVPlayerView {
        let view = AVPlayerView()
        view.controlsStyle = .inline
        view.player = player
        return view
    }

    func updateNSView(_ view: AVPlayerView, context: Context) {
        if view.player !== player {view.player = player}
    }

    static func dismantleNSView(_ view: AVPlayerView, coordinator: ()) {
        view.player?.pause()
        view.player = nil
    }
}
