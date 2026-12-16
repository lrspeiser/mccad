import SwiftUI

/// Estimates from one study changing only the storage module.
struct RouteExamples: Codable {
    struct Layout: Codable {
        let id: String
        let capacity: Int
        let height: Double
    }
    let run: String
    let deck, opening, diameter: Double
    let low, high: Layout
    func matches(_ report:OperatingReview) -> Bool {
        guard let height = report.dimension("height"), let ball = report.dimension("diameter") else {return false}
        return abs(height-opening)<0.001 && abs(ball-diameter)<0.001 && low.height < opening && high.height > opening
    }
}

extension OperatingReview {
    func dimension(_ kind:String) -> Double? {
        let values = limits.filter { $0.kind==kind }
        guard values.count == 1,let v = values.first?.mm ?? values.first?.degrees,v.isFinite,v>0 else {return nil}
        return v
    }
}

/// A side elevation through the passage or up the ramp. This is a schematic,
/// and only the nominal height calculation comes from the study.
struct RouteDiagram: View {
    let report: OperatingReview
    let choice: OperatingReview.Choice
    let examples: RouteExamples?
    let units: DisplayUnits
    let compact: Bool
    private let mint = OutpacePalette.teal
    private let amber = Color(red:1,green:0.72,blue:0.32)
    private let faded = Color(red:0.65,green:0.76,blue:0.80)
    private let hull = Color(red:0.12,green:0.23,blue:0.28)
    private let navy = Color(red:0.038,green:0.081,blue:0.109)
    private var detour: Bool { choice.path == .detour }
    private var both: Bool { choice.path == .both }
    private var ink: Color { detour ? amber:mint }
    private var pair: RouteExamples? {
        guard let examples,examples.matches(report) else {return nil}
        return examples
    }
    private var layout: RouteExamples.Layout? { detour ? pair?.high : pair?.low }
    private func length(_ mm:Double) -> String {
        (mm / units.scale).formatted(.number.precision(.fractionLength(0...2))) + " " + units.symbol
    }
    private var openingText:String {
        let height = report.dimension("height").map{ length($0)+" high" } ?? "Height unknown"
        let width = report.dimension("width").map{ length($0)+" wide" } ?? "Width unknown"
        return height+"  ×  "+width
    }
    private var angleText:String {
        report.dimension("slope").map{ $0.formatted()+"°" } ?? "Angle unknown"
    }
    private var note:String {
        if both {return "Keep the low profile and check traction on the ramp."}
        if detour {
            guard let pair else { return "More room for storage. Check traction and travel time." }
            return "Room for \(pair.high.capacity - pair.low.capacity) more balls. Test traction and trip time."
        }
        return "Check loaded height, bounce and bumper width before relying on this route."
    }

    var body:some View {
        VStack(spacing:0) {
            Canvas { g,size in
                let scale = size.width/720
                g.scaleBy(x:scale,y:scale)
                for x in stride(from:0,through:460,by:20) {
                    line(&g,CGFloat(x),0,CGFloat(x),240,hull.opacity(0.42),0.7)
                }
                for y in stride(from:0,through:240,by:20) {
                    line(&g,0,CGFloat(y),460,CGFloat(y),hull.opacity(0.42),0.7)
                }
                if detour { drawRamp(&g) } else { drawPassage(&g) }
                rect(&g,460,0,260,240,hull.opacity(0.38))
                line(&g,460,0,460,240,hull,1)
                metrics(&g)
            }.aspectRatio(720.0/240,contentMode:.fit)
            if !compact {
                HStack(spacing:8) {
                    Image(systemName:detour ? "arrow.triangle.turn.up.right.diamond":"arrow.up.and.down")
                        .foregroundStyle(ink)
                    Text(note).font(.callout.weight(.medium)).fixedSize(horizontal:false,vertical:true)
                    Spacer(minLength:0)
                }.padding(.vertical,9).padding(.horizontal,14).background(ink.opacity(0.08))
            }
        }.accessibilityElement(children:.ignore)
            .accessibilityLabel(accessible)
    }

    private var accessible:String {
        var fields = [choice.label, detour ? "Ramp "+angleText : "Trench "+openingText]
        if let pair, let layout {
            fields += ["Estimated \(layout.capacity) balls", length(layout.height) + " total height",
                       length(abs(pair.opening-layout.height))+(detour ? " over":" under")+" the nominal opening"]
        }
        return (fields+[note]).joined(separator:". ")
    }
    private func line(_ g:inout GraphicsContext,_ x:CGFloat,_ y:CGFloat,_ u:CGFloat,_ v:CGFloat,_ color:Color,_ weight:CGFloat=2,_ dash:[CGFloat]=[]) {
        var p=Path()
        p.move(to:CGPoint(x:x,y:y))
        p.addLine(to:CGPoint(x:u,y:v))
        g.stroke(p,with:.color(color),style:StrokeStyle(lineWidth:weight,lineCap:.round,dash:dash))
    }
    private func rect(_ g:inout GraphicsContext,_ x:CGFloat,_ y:CGFloat,_ w:CGFloat,_ h:CGFloat,_ color:Color,_ radius:CGFloat=0) {
        g.fill(Path(roundedRect:CGRect(x:x,y:y,width:w,height:h),cornerRadius:radius),with:.color(color))
    }
    private func label(_ g:inout GraphicsContext,_ text:String,_ x:CGFloat,_ y:CGFloat,_ size:CGFloat,_ color:Color,_ weight:Font.Weight = .semibold,_ anchor:UnitPoint = .leading) {
        let t = Text(text).font(.system(size:size,weight:weight,design:.rounded)).foregroundColor(color)
        g.draw(t,at:CGPoint(x:x,y:y),anchor:anchor)
    }
    private func metrics(_ g:inout GraphicsContext) {
        if let layout,let pair {
            label(&g,detour ? "TALL HOPPER  ·  EST." : "LOW HOPPER  ·  EST.",481,25,14,ink,.bold)
            label(&g,"\(layout.capacity) balls",480,60,33,.white,.bold)
            label(&g,length(layout.height)+" overall height",481,93,15,faded)
            line(&g,481,117,698,117,hull)
            let delta = length(abs(pair.opening-layout.height))
            label(&g,delta+(detour ? " over":" below"),480,146,25,detour ? Color(red:1,green:0.57,blue:0.42):mint,.bold)
            label(&g,length(pair.opening)+" trench opening",481,174,15,.white)
            label(&g,"Assumes "+length(pair.deck)+" deck",481,214,14,faded,.medium)
        } else {
            label(&g,"ROUTE CONSTRAINT",480,30,14,ink)
            label(&g,detour ? "More height" : "Low profile",480,70,27,.white,.bold)
            label(&g,detour ? "Check stability" : "Include the load",480,100,17,faded)
            line(&g,481,123,698,123,hull)
            label(&g,detour ? angleText : (report.dimension("height").map(length) ?? "Unknown"),480,158,25,ink)
            label(&g,detour ? "Ramp slope" : "Nominal opening",480,190,16,.white)
            label(&g,"Fit unverified",480,216,14,faded)
        }
    }

    private func drawPassage(_ g:inout GraphicsContext) {
        label(&g,both ? "BOTH ROUTES" : "TRENCH",19,23,15,mint,.bold)
        label(&g,openingText,441,23,15,.white,.semibold,.trailing)
        let roof:CGFloat = 86, floor:CGFloat = 209
        rect(&g,103,roof,258,floor-roof,mint.opacity(0.05))
        rect(&g,103,roof-31,258,31,hull)
        for i in 0..<6 {
            let x=CGFloat(i*43+103)
            line(&g,x,roof-2,x+21,roof-29,mint.opacity(0.69))
            line(&g,x+21,roof-29,x+43,roof-2,mint.opacity(0.69))
        }
        line(&g,102,roof-32,362,roof-32,mint,3)
        line(&g,102,roof,362,roof,mint,3)
        line(&g,34,roof,423,roof,mint,1,[5,5])
        line(&g,16,floor,442,floor,faded,2)
        for y in [roof,floor] {
            let step:CGFloat = y==roof ? 8 : -8
            line(&g,55,y,50,y+step,mint)
            line(&g,55,y,60,y+step,mint)
        }
        line(&g,55,roof,55,floor,mint,1.5)
        if let height=report.dimension("height") {
            var dim=g
            dim.translateBy(x:38,y:148)
            dim.rotate(by:.degrees(-90))
            label(&dim,length(height),0,0,15,.white,.semibold,.center)
        }
        var robot=g
        robot.translateBy(x:218,y:floor)
        let h = pair.map { CGFloat($0.low.height / $0.opening)*123 } ?? 108
        chassis(&robot,tall:false,height:min(122,max(86,h)))
        travel(&g,343,158,420)
        if both {
            line(&g,357,119,408,100,amber,3)
            label(&g,angleText,392,130,14,amber)
        }
        label(&g,"Route schematic  ·  nominal height only",230,227,13,faded,.medium,.center)
    }

    private func drawRamp(_ g:inout GraphicsContext) {
        label(&g,"DETOUR",19,23,15,amber,.bold)
        label(&g,"BUMP  "+angleText,441,23,15,.white,.semibold,.trailing)
        let deg = min(report.dimension("slope") ?? 12,22)
        let rise=CGFloat(tan(deg * .pi / 180))
        let offset:CGFloat=222, y:CGFloat=212
        var ramp=Path()
        ramp.addLines([CGPoint(x:86,y:y),CGPoint(x:361,y:y-275*rise),CGPoint(x:444,y:y-275*rise),
                       CGPoint(x:444,y:y),CGPoint(x:86,y:y)])
        g.fill(ramp,with:.color(amber.opacity(0.105)))
        for i in 1..<17 {
            let dx=CGFloat(i*21)
            line(&g,86+dx,y-min(dx,275)*rise,86+dx-min(18,dx*rise),y,amber.opacity(0.28),1)
        }
        line(&g,15,y,444,y,faded.opacity(0.7),1)
        line(&g,15,y,86,y,amber,3)
        line(&g,86,y,361,y-275*rise,amber,3)
        line(&g,361,y-275*rise,443,y-275*rise,amber,3)
        var robot=g
        robot.translateBy(x:offset,y:y-(offset-86)*rise)
        robot.rotate(by:.degrees(-deg))
        robot.scaleBy(x:0.81,y:0.81)
        chassis(&robot,tall:true,height:159)
        travel(&robot,124,-42,208)
        label(&g,"Route schematic  ·  ramp test needed",230,228,13,faded,.medium,.center)
    }

    private func travel(_ g:inout GraphicsContext,_ x:CGFloat,_ y:CGFloat,_ end:CGFloat) {
        line(&g,x,y,end,y,ink,3,[8,6])
        line(&g,end-11,y-9,end,y,ink,3)
        line(&g,end-11,y+9,end,y,ink,3)
    }

    private func chassis(_ g:inout GraphicsContext,tall:Bool,height h:CGFloat) {
        let metal=Color(red:0.6,green:0.76,blue:0.83)
        let steel=Color(red:0.19,green:0.32,blue:0.39)
        func wheel(_ c:inout GraphicsContext,_ x:CGFloat,_ y:CGFloat,_ radius:CGFloat,_ tint:Color) {
            for (k,fill) in [(1.0,navy),(0.84,tint),(0.63,steel),(0.26,metal)] {
                let r=radius*k
                c.fill(Path(ellipseIn:CGRect(x:x-r,y:y-r,width:r*2,height:r*2)),with:.color(fill))
            }
        }
        // Intake, transparent hopper, transfer rail and two release rollers.
        rect(&g,-88,-27,177,16,steel,4)
        rect(&g,-88,-28,177,4,metal,2)
        for x in [-66,0,66] { wheel(&g,CGFloat(x),-15,15,metal) }
        line(&g,-85,-24,-60,-68,steel,16)
        line(&g,-85,-24,-60,-68,metal,2)
        wheel(&g,-87,-23,11,ink)
        wheel(&g,-60,-68,10,metal)
        line(&g,35,-34,66,-93,steel,20)
        line(&g,35,-34,66,-93,metal,3)
        for i in 0..<4 {wheel(&g,36+CGFloat(i*10),-36-CGFloat(i*18),7,metal)}
        wheel(&g,69,-91,14,ink)
        wheel(&g,83,-68,14,ink)
        let top = -h+2
        rect(&g,-52,top,98,-top-28,hull,3)
        let layers=tall ? 4:2
        let r=min(CGFloat(14),(-top-34)/CGFloat(layers*2)-1)
        for row in 0..<layers {
            for col in 0..<3 {
                let x=CGFloat(col*30-33),y = -31-r-CGFloat(row)*(2*r+2)
                let ball=Path(ellipseIn:CGRect(x:x-r,y:y-r,width:r*2,height:r*2))
                g.fill(ball,with:.radialGradient(Gradient(colors:[.yellow,amber,Color.brown]),
                    center:CGPoint(x:x-r/3,y:y-r/3),startRadius:0,endRadius:r*1.52))
            }
        }
        for x:CGFloat in [-52,46] {
            line(&g,x,top,x,-29,ink,4)
            line(&g,x,top,-3,-29,ink.opacity(0.85),2)
        }
        line(&g,-53,top,47,top,ink,4)
        line(&g,-52,-29,46,-29,ink,4)
    }
}
