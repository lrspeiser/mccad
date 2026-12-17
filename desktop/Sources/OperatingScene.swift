import SwiftUI

/// A functional schematic of the surroundings. No candidate geometry is used.
struct OperatingScene: View {
    let report: OperatingReview
    var compact = false
    var selection: String?
    var examples: RouteExamples?
    @AppStorage(DisplayUnits.key) private var units = DisplayUnits.metric
    private let teal = OutpacePalette.teal
    private let gold = Color(red: 1, green: 0.74, blue: 0.35)
    private let blue = Color(red: 0.48, green: 0.71, blue: 0.97)
    private let plate = Color(red: 0.16, green: 0.28, blue: 0.34)
    private var field: Bool { report.scene == "robot_field" }
    private func limit(_ kind: String) -> String {
        let candidates = report.limits.filter { $0.kind == kind }
        guard candidates.count == 1, let row = candidates.first, row.mm != nil || row.degrees != nil else { return "?" }
        return row.value(units)
    }

    private var choice: OperatingReview.Choice? {
        report.choices.first { $0.label == (selection ?? report.answer) }
    }
    private var focus: Int? {
        if let focus = choice?.focus_step { return focus }
        return choice?.path == nil ? nil : 2
    }

    var body: some View {
        VStack(spacing:0) {
            if let choice, choice.path != nil, field,
               (report.question+" "+report.limits.map(\.label).joined()).localizedCaseInsensitiveContains("trench") {
                RouteDiagram(report:report,choice:choice,examples:examples,units:units,compact:compact)
            } else {
                overview
                if let choice, !compact {
                    HStack(spacing:8) {
                        Image(systemName:"arrow.triangle.branch")
                        Text(choice.label+" · "+choice.consequence).font(.callout.weight(.medium))
                            .fixedSize(horizontal:false,vertical:true)
                        Spacer(minLength:0)
                    }.foregroundStyle(teal).padding(10).background(teal.opacity(0.10))
                }
            }
        }
        .background(Color(red:0.047,green:0.105,blue:0.14))
        .clipShape(RoundedRectangle(cornerRadius:14))
        .overlay { RoundedRectangle(cornerRadius:14).stroke(plate) }
    }

    private var useView: UseScene? {
        if let view = choice?.view ?? report.view {return view}
        let job = report.job.lowercased()
        if job.contains("handheld"), job.contains("opener"), job.contains("can"),
           job.contains("household"), report.steps.joined().lowercased().contains("squeeze") {
            return .opener(.setting)
        }
        return nil
    }

    private var overview: some View {
        VStack(spacing: 0) {
            if let view = useView {
                InUsePicture(scene:view).padding(8)
            } else {
                schematic
            }
            if !compact { steps }
        }
    }

    private var schematic: some View {
            Canvas { c, size in
                let ratio = size.width / 720
                c.scaleBy(x: ratio, y: ratio)
                for x in stride(from: CGFloat(0), through: 720, by: 20) {
                    stroke(&c, [CGPoint(x:x,y:0),CGPoint(x:x,y:224)], plate.opacity(0.28), 0.65)
                }
                for y in stride(from: CGFloat(0), through: 224, by: 20) {
                    stroke(&c, [CGPoint(x:0,y:y),CGPoint(x:720,y:y)], plate.opacity(0.28), 0.65)
                }
                if field || report.scene == "clearance" { passage(&c) } else { process(&c) }
            }.aspectRatio(720/224, contentMode: .fit)
    }

    private var steps: some View {
            HStack(alignment:.center,spacing:4) {
                ForEach(Array(report.steps.enumerated()),id:\.offset) { index, label in
                    if index>0 { Image(systemName:"arrow.right").font(.caption).foregroundStyle(.secondary) }
                    Text(label).font(.callout.weight(.medium)).multilineTextAlignment(.center)
                        .lineLimit(2).frame(maxWidth:.infinity)
                        .foregroundStyle(focus == index+1 ? teal : Color.primary)
                }
            }.padding(.vertical,10).background(plate.opacity(0.38))
        .accessibilityElement(children:.combine)
        .accessibilityLabel(([report.job] + report.steps + report.limits.map { $0.label + " " + $0.value(units) }).joined(separator:", "))
    }

    private func stroke(_ c: inout GraphicsContext,_ points:[CGPoint],_ color:Color,_ weight:CGFloat=2,_ dash:[CGFloat]=[]) {
        var p=Path()
        p.addLines(points)
        c.stroke(p,with:.color(color),style:StrokeStyle(lineWidth:weight,lineCap:.round,lineJoin:.round,dash:dash))
    }

    private func line(_ c: inout GraphicsContext,_ x:CGFloat,_ y:CGFloat,_ u:CGFloat,_ v:CGFloat,_ color:Color,_ weight:CGFloat=2,_ dash:[CGFloat]=[]) {
        stroke(&c,[CGPoint(x:x,y:y),CGPoint(x:u,y:v)],color,weight,dash)
    }

    private func box(_ c: inout GraphicsContext,_ x:CGFloat,_ y:CGFloat,_ w:CGFloat,_ h:CGFloat,_ color:Color,_ fill:Color) {
        let p=Path(roundedRect:CGRect(x:x,y:y,width:w,height:h),cornerRadius:3)
        c.fill(p,with:.color(fill))
        c.stroke(p,with:.color(color),lineWidth:1.6)
    }

    private func label(_ c:inout GraphicsContext,_ text:String,_ x:CGFloat,_ y:CGFloat,_ color:Color,_ size:CGFloat=15) {
        c.draw(Text(text).font(.system(size:size,weight:.semibold,design:.rounded)).foregroundColor(color),at:CGPoint(x:x,y:y))
    }

    private func ball(_ c:inout GraphicsContext,_ x:CGFloat,_ y:CGFloat,_ r:CGFloat=10) {
        c.fill(Path(ellipseIn:CGRect(x:x-r,y:y-r,width:r*2,height:r*2)),
               with:.radialGradient(Gradient(colors:[.yellow,gold,Color.brown]),center:CGPoint(x:x-r/3,y:y-r/3),startRadius:0,endRadius:r*1.5))
    }

    private func dimension(_ c:inout GraphicsContext,_ x:CGFloat,_ y:CGFloat,_ end:CGFloat) {
        line(&c,x,y,x,end,teal,1.5)
        for (a,b) in [(y,y+6),(end,end-6)] {
            line(&c,x-8,a,x+8,a,teal,1.5)
            line(&c,x,a,x-4,b,teal,1.5)
            line(&c,x,a,x+4,b,teal,1.5)
        }
    }

    private func passage(_ c:inout GraphicsContext) {
        let caption = field && (report.job+" "+report.question+" "+report.limits.map(\.label).joined()).localizedCaseInsensitiveContains("trench") ? "TRENCH" : "OPENING"
        line(&c,16,190,704,190,blue.opacity(0.7),2)
        line(&c,16,195,704,195,plate,5)
        // Overhead structure and clear boundary.
        label(&c,caption,281,31,teal,14)
        box(&c,161,49,240,37,teal,plate)
        for i in 0..<6 {
            let x=CGFloat(162+i*40)
            line(&c,x,84,x+20,51,teal.opacity(0.8))
            line(&c,x+20,51,x+39,84,teal.opacity(0.8))
        }
        box(&c,162,87,238,101,.clear,teal.opacity(0.06))
        dimension(&c,183,87,189)
        label(&c,limit("height") == "?" ? "Height unknown" : limit("height")+" high",283,116,.white,20)
        label(&c,limit("width") == "?" ? "Width unknown" : limit("width")+" wide",283,140,teal,15)
        line(&c,133,169,411,169,teal,2.6,[8,6])
        line(&c,400,161,412,169,teal,2.6)
        line(&c,400,177,412,169,teal,2.6)
        if field {
            for (x,y) in [(37,179),(61,179),(85,179),(109,179),(49,159),(73,159),(97,159)] {
                ball(&c,CGFloat(x),CGFloat(y))
            }
            label(&c,report.limits.contains(where:{$0.label.localizedCaseInsensitiveContains("FUEL")}) ? "FUEL":"BALL",72,81,gold,14)
            label(&c,"Ø "+limit("diameter"),72,104,.white)
            line(&c,73,118,73,140,gold,1,[3,4])
            if report.limits.contains(where: { $0.kind == "slope" }) {
                let p = [CGPoint(x:418,y:189),CGPoint(x:481,y:163),CGPoint(x:514,y:163),CGPoint(x:577,y:189)]
                var ramp=Path()
                ramp.addLines(p)
                c.fill(ramp,with:.color(gold.opacity(0.19)))
                stroke(&c,p,gold,3)
                label(&c,"BUMP  "+limit("slope"),496,143,gold,14)
            }
            var arc = Path()
            arc.move(to: CGPoint(x:430,y:116))
            arc.addQuadCurve(to:CGPoint(x:638,y:64),control:CGPoint(x:515,y:-45))
            c.stroke(arc,with:.color(gold),style:StrokeStyle(lineWidth:2,dash:[6,6]))
            ball(&c,532,26,8)
            box(&c,613,122,59,67,blue,plate)
            stroke(&c,[CGPoint(x:591,y:74),CGPoint(x:615,y:122),CGPoint(x:669,y:122),CGPoint(x:694,y:74)],blue,3)
            line(&c,588,74,697,74,blue,6)
            for i in 0..<4 {line(&c,603+CGFloat(i*26),78,620+CGFloat(i*14),120,blue.opacity(0.6),1)}
            label(&c,report.limits.contains(where:{$0.label.localizedCaseInsensitiveContains("HUB")}) ? "HUB":"TARGET",657,29,blue,14)
            label(&c,limit("target_height"),657,49,.white,15)
        } else {
            box(&c,29,118,82,70,blue,plate)
            line(&c,38,128,101,177,blue)
            line(&c,38,177,101,128,blue)
            label(&c,"LOAD",70,92,blue,14)
            label(&c,"CLEARANCE",559,75,teal)
            label(&c,"Allow for movement",559,100,.white,16)
            for x in [CGFloat(497),558,619] { box(&c,x,136,46,52,blue,plate) }
        }
        label(&c,"Schematic  ·  not to scale",360,211,.secondary,12)
    }

    private func process(_ c:inout GraphicsContext) {
        let icons = report.scene=="load" ? ["arrow.down.to.line","square.stack.3d.up","scalemass"] :
            report.scene=="workspace" ? ["person.crop.circle","hand.point.up.left","checkmark.circle"] :
            ["square.stack.3d.up","arrow.triangle.2.circlepath","shippingbox"]
        for i in 0..<3 {
            let x=CGFloat(114+i*246), color=[blue,teal,gold][i]
            let circle=Path(ellipseIn:CGRect(x:x-57,y:50,width:114,height:114))
            let selected = focus == i+1
            c.fill(circle,with:.color(color.opacity(selected ? 0.3:0.09)))
            if selected { c.stroke(Path(ellipseIn:CGRect(x:x-64,y:43,width:128,height:128)),with:.color(teal),lineWidth:3) }
            c.stroke(circle,with:.color(color),lineWidth:1.5)
            var image=c.resolve(Image(systemName:icons[i]))
            image.shading = .color(color)
            c.draw(image,in:CGRect(x:x-23,y:84,width:46,height:46))
            if i<2 {
                line(&c,x+76,108,x+170,108,teal,2,[5,6])
                line(&c,x+159,101,x+170,108,teal)
                line(&c,x+159,115,x+170,108,teal)
            }
            label(&c,["INPUT","OPERATION","OUTCOME"][i],x,192,color,13)
        }
    }
}
