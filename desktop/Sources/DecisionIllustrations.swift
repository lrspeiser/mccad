import SwiftUI

/// Local, qualitative diagrams. Never interpret chat as drawing instructions or dimensions.
enum UseSketch: String {
    case oneCan, manyCans, household, commercial, handheld, counter, cutter, tab, rim

    static func match(_ text:String) -> UseSketch? {
        let s=text.lowercased()
        if s.contains("counter-mounted") || s.contains("countertop") || s.contains("bench-mounted") {return .counter}
        if s.contains("handheld") || s.contains("hand-held") {return .handheld}
        if s.contains("pull-tab") || s.contains("pull tab") || s.contains("ring tab") {return .tab}
        if s.contains("traditional") || s.contains("sealed lid") {return .cutter}
        if s.contains("commercial") || s.contains("food-service") {return .commercial}
        if s.contains("household") {return .household}
        if s.contains("range") || s.contains("multiple sizes") || s.contains("several sizes") {return .manyCans}
        if s.contains("one standard") || s.contains("one size") || s.contains("single size") {return .oneCan}
        return nil
    }
}

struct InterfaceArt:View {
    let kind:UseSketch
    var body:some View {
        Canvas { context,size in
            let k=min(size.width/300,size.height/164)
            context.translateBy(x:(size.width-300*k)/2,y:(size.height-164*k)/2)
            context.scaleBy(x:k,y:k)
            let pen=DiagramPen(context:context)
            pen.render(kind)
        }
    }
}

private struct DiagramPen {
    let context:GraphicsContext
    let blue=Color(red:0.48,green:0.68,blue:0.80)
    let teal=OutpacePalette.teal
    let white=Color(red:0.81,green:0.92,blue:0.96)
    let gold=Color(red:1,green:0.70,blue:0.27)
    let dark=Color(red:0.04,green:0.10,blue:0.14)
    let steel=Color(red:0.16,green:0.31,blue:0.39)

    func line(_ x:CGFloat,_ y:CGFloat,_ u:CGFloat,_ v:CGFloat,_ color:Color,_ width:CGFloat=1.5,_ dashed:Bool=false) {
        var p=Path()
        p.move(to:CGPoint(x:x,y:y))
        p.addLine(to:CGPoint(x:u,y:v))
        context.stroke(p,with:.color(color),style:StrokeStyle(lineWidth:width,lineCap:.round,dash:dashed ? [3,4]:[]))
    }
    func oval(_ x:CGFloat,_ y:CGFloat,_ a:CGFloat,_ b:CGFloat,_ color:Color,_ fill:Color = .clear,_ width:CGFloat=1.5) {
        let p=Path(ellipseIn:CGRect(x:x-a,y:y-b,width:a*2,height:b*2))
        context.fill(p,with:.color(fill))
        context.stroke(p,with:.color(color),lineWidth:width)
    }
    func arrow(_ x:CGFloat,_ y:CGFloat,_ u:CGFloat,_ v:CGFloat,_ c:Color) {
        let a=atan2(v-y,u-x)
        line(x,y,u,v,c,2)
        for offset in [-0.52,0.52] as [CGFloat] {
            line(u,v,u-7*cos(a+offset),v-7*sin(a+offset),c,2)
        }
    }
    func can(_ x:CGFloat,_ top:CGFloat,_ r:CGFloat,_ h:CGFloat, rim:Color) {
        let ry=r*0.32
        let bottom=top+h
        oval(x,bottom,r,ry,blue,steel)
        let rect=CGRect(x:x-r,y:top,width:r*2,height:h)
        context.fill(Path(rect),with:.linearGradient(Gradient(colors:[dark,steel,blue.opacity(0.5),steel,dark]),
            startPoint:CGPoint(x:x-r,y:top),endPoint:CGPoint(x:x+r,y:top)))
        for d in [-r,r] {line(x+d,top,x+d,bottom,blue)}
        for fraction in [0.24,0.31,0.74,0.81,0.96] as [CGFloat] {
            let y=top+fraction*h
            var band=Path()
            band.move(to:CGPoint(x:x-r,y:y))
            band.addCurve(to:CGPoint(x:x+r,y:y),control1:CGPoint(x:x-r,y:y+ry*1.34),control2:CGPoint(x:x+r,y:y+ry*1.34))
            context.stroke(band,with:.color(blue.opacity(0.54)),lineWidth:1)
        }
        oval(x,top+3,r+1,ry,rim,steel)
        oval(x,top,r+1,ry,rim,steel,2.3)
        oval(x,top,r-4,ry-2,white.opacity(0.64),dark.opacity(0.45))
        oval(x,top,r*0.65,ry*0.62,blue.opacity(0.6))
    }
    func wheel(_ x:CGFloat,_ y:CGFloat,_ r:CGFloat,_ c:Color,teeth:Bool=false) {
        oval(x,y,r,r,c,steel,2)
        if teeth {
            for i in 0..<20 {
                let a=CGFloat(i)*CGFloat.pi/10
                line(x+cos(a)*(r-3),y+sin(a)*(r-3),x+cos(a)*(r+2),y+sin(a)*(r+2),c,2)
            }
        }
        oval(x,y,r*0.62,r*0.62,c.opacity(0.6))
        oval(x,y,r*0.22,r*0.22,white,dark)
    }
    func label(_ text:String,_ x:CGFloat,_ y:CGFloat,_ color:Color) {
        context.draw(Text(text).font(.system(size:11,weight:.semibold)).foregroundColor(color),at:CGPoint(x:x,y:y))
    }
    func render(_ kind:UseSketch) {
        switch kind {
        case .household,.commercial:
            let large=kind == .commercial
            let shift:CGFloat=large ? 2 : 42
            if large {
                can(224,35,56,100,rim:gold)
                line(281,35,294,35,gold,1,true)
                line(281,135,294,135,gold,1,true)
                arrow(289,85,289,35,gold)
                arrow(289,85,289,135,gold)
                label("Extra clearance",222,9,gold)
            }
            can(shift+145,76,38,63,rim:teal)
            can(shift+81,91,29,50,rim:teal)
            can(shift+29,108,21,35,rim:teal)
            if !large {
                label("Household range",145,26,white)
                line(shift+10,46,shift+10,81,blue,1,true)
                line(shift+182,46,shift+182,64,blue,1,true)
                arrow(shift+99,46,shift+10,46,teal)
                arrow(shift+99,46,shift+182,46,teal)
            }
        case .oneCan:
            can(150,54,54,79,rim:teal)
            line(96,24,96,47,blue,1,true);line(204,24,204,47,blue,1,true)
            arrow(147,28,96,28,teal);arrow(153,28,204,28,teal)
            label("One profile",150,13,white)
        case .manyCans:
            can(216,38,51,92,rim:teal)
            can(58,62,34,74,rim:teal)
            can(125,89,42,54,rim:teal)
        case .handheld:
            can(83,69,55,64,rim:gold)
            line(129,65,274,35,blue,16);line(129,65,274,87,blue,16)
            line(165,58,274,35,teal,15);line(167,71,274,87,teal,15)
            line(165,55,274,32,white.opacity(0.65),2)
            line(166,69,273,84,white.opacity(0.55),2)
            line(117,69,158,63,steel,24)
            wheel(128,69,12,gold);wheel(151,64,10,white)
            line(129,59,129,32,blue,7)
            line(110,38,148,26,teal,12)
            oval(129,32,5,4,white,steel)
            arrow(241,10,241,28,gold);arrow(241,111,241,90,gold)
            label("Squeeze",239,126,gold)
            arrow(91,25,104,14,teal);label("Turn",70,29,teal)
        case .counter:
            line(28,142,274,142,blue,6);line(225,140,225,25,steel,19)
            line(225,140,225,25,blue,3)
            line(200,137,251,137,teal,8)
            can(125,65,49,57,rim:gold)
            line(171,52,225,52,blue,18)
            wheel(171,58,12,gold);line(171,58,142,23,teal,8)
            line(142,23,116,23,white,10)
            arrow(234,100,263,100,teal)
            label("Fixed",261,88,teal)
        case .tab:
            can(149,96,80,32,rim:blue)
            line(132,95,204,42,steel,16);line(132,95,204,42,teal,9)
            oval(131,96,7,5,white,dark)
            oval(177,63,21,12,white,.clear,5)
            arrow(220,74,220,29,gold)
            label("Lift tab",155,23,white)
        case .cutter:
            can(130,84,81,44,rim:gold)
            wheel(193,65,23,teal);wheel(226,98,19,blue,teeth:true)
            arrow(71,44,116,34,teal);label("Cut lid",75,27,white)
        case .rim:
            // Axial section through an unmeasured rim. The drawing shows the two
            // contact surfaces only. No clearances or cutting depth are implied.
            line(17,89,140,89,blue,4);line(140,89,140,72,gold,4)
            line(155,74,155,151,blue,4);oval(148,71,10,10,gold,steel,4)
            wheel(112,62,26,teal);wheel(181,106,22,blue,teeth:true)
            label("Cutting wheel",62,17,teal);line(89,24,101,36,teal)
            label("Rim",194,35,gold);line(181,41,155,63,gold)
            label("Lid",42,75,white)
            label("Feed wheel",251,117,white);line(202,111,214,117,white)
            arrow(72,62,82,62,teal);arrow(225,95,209,95,teal)
        }
    }
}

/// The model can supply only bounded shapes and plain labels. No scripts, URLs or markup.
struct MarkDiagram:View {
    let marks:[CADDesignQuestion.Mark]
    var body:some View {
        Canvas { context,size in
            let scale=min(size.width/300,size.height/164)
            context.translateBy(x:(size.width-300*scale)/2,y:(size.height-164*scale)/2)
            context.scaleBy(x:scale,y:scale)
            let pen=DiagramPen(context:context)
            for mark in marks.prefix(14) {
                guard mark.xyxy.count==4,mark.xyxy.allSatisfy({(0...100).contains($0)}) else {continue}
                let q=mark.xyxy.map { CGFloat($0) / 100 }
                let x=10+280*q[0],y=9+146*q[1],u=10+280*q[2],v=9+146*q[3]
                let color=mark.tone=="action" ? pen.teal : (mark.tone=="interface" ? pen.gold : pen.blue)
                let bounds=CGRect(x:min(x,u),y:min(y,v),width:abs(x-u),height:abs(y-v))
                switch mark.shape {
                case "box","ellipse":
                    let path=mark.shape=="box" ? Path(roundedRect:bounds,cornerRadius:4) : Path(ellipseIn:bounds)
                    context.fill(path,with:.color(color.opacity(0.18)))
                    context.stroke(path,with:.color(color),lineWidth:2)
                case "arrow":pen.arrow(x,y,u,v,color)
                case "line":pen.line(x,y,u,v,color,2)
                default:continue
                }
                if !mark.label.isEmpty {
                    let label=String(mark.label.prefix(22))
                    let safe=CGFloat(label.count)*3.5+6
                    let midX=min(300-safe,max(safe,bounds.midX))
                    let midY=mark.shape=="line" || mark.shape=="arrow" ? max(9,bounds.midY-10) : bounds.midY
                    pen.label(label,midX,midY,pen.white)
                }
            }
        }.accessibilityLabel(marks.map(\.label).joined(separator:", "))
    }
}

struct ChoicePicture:View {
    let choice:ChatDecisions.Choice
    let opener:Bool
    let index:Int
    var body:some View {
        Group {
            if let marks=choice.marks, !marks.isEmpty {
                MarkDiagram(marks:marks)
            } else if opener,let use=UseSketch.match(choice.title) {
                InterfaceArt(kind:use)
            } else if let principle=choice.drawing,principle != "other" {
                PrincipleSketch(principle:principle)
            } else {
                let topic=(choice.title+" "+choice.detail).lowercased()
                let kinds:[(String,String)]=[
                    ("counter","table.furniture"),("hand","hand.raised"),("mount","pin"),
                    ("portable","figure.walk"),("charge","battery.100.bolt"),("water","drop"),
                    ("outdoor","sun.max"),("indoor","house"),("wall","rectangle.portrait"),
                    ("range","arrow.left.and.right"),("single","square"),("multiple","square.stack.3d.up"),
                    ("storage","cabinet"),("weight","scalemass"),("electric","bolt"),("height","arrow.up.and.down"),
                    ("wheel","gearshape"),("lever","point.topleft.down.to.point.bottomright.curvepath"),
                    ("fold","rectangle.compress.vertical"),("screen","display"),("size","ruler")]
                if let icon=kinds.first(where:{topic.contains($0.0)})?.1 {
                    Image(systemName:icon).font(.system(size:42,weight:.light)).foregroundStyle(OutpacePalette.teal)
                        .frame(maxWidth:.infinity,maxHeight:.infinity)
                } else if opener {
                    InterfaceArt(kind:topic.contains("rim") || topic.contains("wheel") ? .rim : .cutter)
                } else {
                    // Never draw invented geometry when the conversation supplied none.
                    Label(choice.title,systemImage:"bubble.left").font(.headline)
                        .foregroundStyle(OutpacePalette.teal).multilineTextAlignment(.center)
                        .padding(10).frame(maxWidth:.infinity,maxHeight:.infinity)
                }
            }
        }.accessibilityLabel(choice.title)
    }
}

struct DecisionSurface<Content:View>:View {
    @ViewBuilder var content:Content
    var body:some View {
        content.background {
            ZStack {
                OutpacePalette.surface
                Canvas { c,s in
                    for x in stride(from:CGFloat(12),to:s.width,by:17) {
                        for y in stride(from:CGFloat(12),to:s.height,by:17) {
                            c.fill(Path(ellipseIn:CGRect(x:x,y:y,width:1.5,height:1.5)),with:.color(.white.opacity(0.14)))
                        }
                    }
                }
            }
        }.clipShape(RoundedRectangle(cornerRadius:12))
    }
}

struct DecisionContext:View {
    let board:ChatDecisions
    var body:some View {
        let chosen=board.answered.compactMap {row in row.selection.map {row.choices[$0]} }
        let sketches=chosen.compactMap {UseSketch.match($0.title)}
        if board.isCanOpener, let kind=sketches.last(where:{[.handheld,.counter,.cutter,.tab].contains($0)}) ?? sketches.last {
            DecisionSurface {
                HStack(spacing:4) {
                    InterfaceArt(kind:kind)
                        .accessibilityLabel("Use sketch · "+(chosen.last?.title ?? ""))
                    if kind == .handheld || kind == .counter || kind == .cutter {
                        Divider().padding(.vertical,20)
                        InterfaceArt(kind:.rim).accessibilityLabel("Rim section with cutting and feed wheels")
                    }
                }.frame(height:194).padding(.horizontal,5)
            }
            if kind != .tab {
                Label("Grip the rim and cut the lid. Check the fit where both wheels meet the rim.",systemImage:"scope")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            }
        } else if !chosen.isEmpty {
            DecisionSurface {
                HStack(spacing:12) {
                    ForEach(Array(chosen.suffix(3).enumerated()),id:\.offset) {i,choice in
                        if i>0 {Image(systemName:"arrow.right").foregroundStyle(.secondary)}
                        VStack {
                            ChoicePicture(choice:choice,opener:false,index:i).frame(height:112)
                            Text(choice.title).font(.headline)
                        }.frame(maxWidth:.infinity)
                    }
                }.padding(15)
            }
        }
    }
}
