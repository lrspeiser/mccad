import SwiftUI
import UniformTypeIdentifiers

/// A native ProgressView contains an AppKit layer absent from exported movie frames.
struct MotionMeter: View {
    let value:Double
    let color:Color
    var body:some View {
        GeometryReader { area in
            ZStack(alignment:.leading) {
                Capsule().fill(Color.white.opacity(0.14))
                Capsule().fill(color).frame(width:area.size.width * min(1,max(0,value)))
            }
        }.frame(height:5)
         .accessibilityLabel("Progress")
         .accessibilityValue(value.formatted(.percent.precision(.fractionLength(0))))
    }
}

struct MotionFrame: View {
    let rigs: [MotionRig]
    let t: Double
    var quality = false
    private let teal = OutpacePalette.teal
    private let amber = Color(red:1,green:0.70,blue:0.29)
    private let tile = Color(red:0.075,green:0.131,blue:0.164)

    var body: some View {
        HStack(alignment:.top,spacing:10) {
            ForEach(rigs.indices,id:\.self) {i in card(i,rigs[i])}
        }
    }

    private func card(_ i:Int,_ rig:MotionRig) -> some View {
        let pictures = rig.sample(t,quality:quality,tall:quality && rigs.allSatisfy { $0.detailCamera == nil })
        let current = rig.phase(t)
        let accent = i == 0 ? teal : amber
        return VStack(alignment:.leading,spacing:8) {
            HStack(alignment:.firstTextBaseline) {
                Text(i == 0 ? "A":"B").font(.headline.bold())
                    .foregroundStyle(.black).padding(.horizontal,6).padding(.vertical,2)
                    .background(accent,in:RoundedRectangle(cornerRadius:5))
                Text(rig.title).font(.headline).lineLimit(2).minimumScaleFactor(0.83)
                Spacer(minLength:0)
            }
            Image(nsImage:pictures.0).resizable().scaledToFit()
                .background(LinearGradient(colors:[Color(red:0.15,green:0.245,blue:0.286),
                                                  OutpacePalette.surface],startPoint:.top,endPoint:.bottom))
                .clipShape(RoundedRectangle(cornerRadius:10))
                .accessibilityLabel(current.action)
            if let close = pictures.1 {
                HStack(spacing:5) {
                    Text("Cutaway").fontWeight(.semibold)
                    Spacer(minLength:0)
                    Circle().fill(teal).frame(width:7,height:7)
                    Text("Cutter")
                    Circle().fill(amber).frame(width:7,height:7)
                    Text("Feed wheel")
                }.font(.caption).lineLimit(1).minimumScaleFactor(0.75)
                Image(nsImage:close).resizable().scaledToFit().background(OutpacePalette.surface)
                    .clipShape(RoundedRectangle(cornerRadius:10))
                    .accessibilityLabel("Cutter inside the seam and feed wheel beneath the rim")
            }
            if let feed = rig.progress {
                HStack {
                    Text("Lid travel").font(.caption)
                    MotionMeter(value:feed(t),color:accent)
                    Text("\(Int((360 * feed(t)).rounded()))°").font(.caption.monospacedDigit())
                }
            }
            Text(current.title).foregroundStyle(accent).font(.headline)
            Text(current.action).font(.callout).fixedSize(horizontal:false,vertical:true)
                .frame(minHeight:quality ? 42:0,alignment:.top)
        }.padding(11).frame(maxWidth:.infinity,alignment:.topLeading)
            .background(tile,in:RoundedRectangle(cornerRadius:14))
            .overlay {RoundedRectangle(cornerRadius:14).stroke(accent.opacity(0.2))}
    }
}

@MainActor struct MotionPlayer:View {
    let concepts: [WorkflowConcept]
    @State private var rigs: [MotionRig] = []
    @State private var position = 0.0
    @State private var playing = false
    @State private var speed = 1.0
    @State private var saving = false
    @State private var message: String?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var left = 0
    @State private var right = 1

    private func load() {
        let selection = [left,right].filter { concepts.indices.contains($0) }
        rigs = selection.compactMap { MotionRig(concepts[$0]) }
        if rigs.count != selection.count {
            rigs = []
            message = "Couldn’t load the motion. Check the part references and graphics support."
        }
        position = 0
        playing = !reduceMotion && !rigs.isEmpty
    }

    private func seek(_ value: Double) {
        playing = false
        position = value
    }
    private var controls: some View {
        VStack(spacing:9) {
            HStack {
                Button {
                    if position >= 1 {position = 0}
                    playing.toggle()
                } label: { Image(systemName:playing ? "pause.fill" : "play.fill") }
                    .accessibilityLabel(playing ? "Pause" : "Play")
                    .accessibilityIdentifier("motion-play")
                Button { seek(0) } label: {Image(systemName:"backward.end.fill")}
                    .accessibilityLabel("Return to start")
                Slider(value:Binding(get:{position},set:{seek($0)}),in:0...1)
                    .accessibilityLabel("Scrub both concepts")
                Picker("Speed",selection:$speed) {
                    Text("½×").tag(0.5)
                    Text("1×").tag(1.0)
                    Text("2×").tag(2.0)
                }.labelsHidden().frame(width:66)
                Button { exportMovie() } label: {
                    Image(systemName:"square.and.arrow.up")
                }.accessibilityLabel("Save MP4").help("Save MP4")
            }
            if let first=rigs.first {
                let phases = first.phases
                let synchronized = rigs.allSatisfy { $0.phases.map(\.at) == phases.map(\.at) && $0.phases.map(\.title) == phases.map(\.title) }
                HStack(spacing:5) {
                    ForEach(phases.indices,id:\.self) { i in
                        let phase=phases[i]
                        let active=first.phase(position)==phase
                        Button {seek(Double(phase.at)/100)} label: {
                            Text(synchronized ? phase.title : "\(phase.at)%")
                                .font(.callout.weight(.medium)).lineLimit(1).minimumScaleFactor(0.65)
                                .frame(maxWidth:.infinity).padding(.vertical,5)
                                .foregroundStyle(active ? Color.black : .primary)
                                .background(active ? OutpacePalette.teal:Color.white.opacity(0.08),in:RoundedRectangle(cornerRadius:5))
                        }.buttonStyle(.plain).accessibilityIdentifier("motion-phase-\(i)")
                    }
                }
            }
        }.controlSize(.small)
    }

    var body: some View {
        VStack(alignment:.leading,spacing:9) {
            Text("Concept motion").font(.title2.bold())
            Text("Illustrative motion and timing · Forces, fit and performance unverified")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            if concepts.count>2 {
                HStack {
                    Picker("A",selection:$left) {
                        ForEach(concepts.indices.filter{$0 != right},id:\.self) {Text(concepts[$0].name).tag($0)}
                    }.onChange(of:left) { _,_ in load() }
                    Picker("B",selection:$right) {
                        ForEach(concepts.indices.filter{$0 != left},id:\.self) {Text(concepts[$0].name).tag($0)}
                    }.onChange(of:right) { _,_ in load() }
                }
            }
            if !rigs.isEmpty {
                controls
                ScrollView {
                    MotionFrame(rigs:rigs,t:position)
                        .frame(maxWidth:rigs.count == 2 ? 940:480)
                        .frame(maxWidth:.infinity)
                }
            }
            if saving { ProgressView("Saving movie…") }
            if let message {Text(message).font(.callout).textSelection(.enabled)}
        }.padding(14).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
            .background(OutpacePalette.surface).disabled(saving)
            .onAppear {load()}
            .onChange(of:reduceMotion) { _,reduce in if reduce {playing = false} }
            .task(id:playing) {
                guard playing else {return}
                let clock = ContinuousClock()
                var last = clock.now
                while !Task.isCancelled {
                    do {try await Task.sleep(for:.milliseconds(40))} catch {break}
                    let next = clock.now
                    let elapsed = last.duration(to:next).components
                    last = next
                    let dt = Double(elapsed.seconds)+Double(elapsed.attoseconds)/1e18
                    position = min(1,position + speed*dt/MotionMovie.duration)
                    if position >= 1 {playing = false;break}
                }
            }
    }

    private func exportMovie() {
        playing = false
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.mpeg4Movie]
        panel.nameFieldStringValue = "Outpace motion.mp4"
        guard panel.runModal() == .OK, let url = panel.url else {return}
        saving = true
        message = nil
        let current = rigs
        Task {
            defer {saving = false}
            do {
                let data = try await MotionMovie.render(current)
                try data.write(to:url,options:.atomic)
                message = "Saved \(url.lastPathComponent)"
            } catch {message = error.localizedDescription}
        }
    }
}
