import AppKit
import PDFKit
import SwiftUI
import UniformTypeIdentifiers

/// Page coordinates are stored as fractions of the visible sheet. Changing page never moves the ink.
struct PageMark:Identifiable {
    let id=UUID()
    let tool:SketchStroke.Tool
    var points:[CGPoint]
    func path(_ size:CGSize)->Path {
        var stroke=SketchStroke(tool:tool,ink:.red,points:[])
        stroke.points=points.map{CGPoint(x:$0.x*size.width,y:$0.y*size.height)}
        return stroke.path
    }
}

struct MarkedPage:View {
    let image:NSImage
    let marks:[PageMark]
    var body:some View {
        Image(nsImage:image).resizable()
            .background(Color.white)
            .overlay {
                Canvas{ctx,size in
                    for mark in marks {
                        let stroke=mark.path(size)
                        ctx.stroke(stroke,with:.color(.white.opacity(0.85)),style:StrokeStyle(lineWidth:max(3,size.width*0.0065),lineCap:.round,lineJoin:.round))
                        ctx.stroke(stroke,with:.color(Color(red:0.88,green:0.19,blue:0.095)),style:StrokeStyle(lineWidth:max(2,size.width*0.004),lineCap:.round,lineJoin:.round))
                    }
                }
            }
    }
}

@MainActor struct GoalPages:View {
    @ObservedObject var workflow:WorkflowState
    @Binding var comment:String
    let sketch:(()->Void)?
    let submit:(String)->Void
    let canSend:Bool
    @State private var image:NSImage?
    @State private var pdf:PDFDocument?
    @State private var page=0
    @State private var title=""
    @State private var tool=SketchStroke.Tool.pen
    @State private var marks:[Int:[PageMark]]=[:]
    @State private var live:PageMark?
    @State private var issue=""
    @State private var busy=false
    @State private var receipt=""
    private var count:Int {pdf?.pageCount ?? 1}
    private var eligible:[WorkflowFile] {workflow.document.attachments.filter{$0.media_type=="application/pdf" || $0.media_type.hasPrefix("image/")}}
    private var current:[PageMark] {marks[page] ?? []}
    private var stamp:String {"\(title) · page \(page+1)"}
    private func select(_ url:URL,title:String?=nil) {
        guard let source=PDFDocument(url:url),source.pageCount>0,!source.isLocked else{
            guard let picture=NSImage(contentsOf:url),picture.isValid,picture.size.width>0,picture.size.height>0 else{
                issue="Choose an unlocked PDF or a readable image.";return
            }
            self.title=title ?? url.lastPathComponent
            image=picture;pdf=nil;page=0;live=nil;marks=[:];issue="";receipt="";return
        }
        self.title=title ?? url.lastPathComponent
        pdf=source;marks=[:];issue="";receipt=""
        display(0)
    }
    private func display(_ number:Int) {
        guard let item=pdf?.page(at:number) else{return}
        live=nil;page=number
        image=item.thumbnail(of:CGSize(width:1800,height:1800),for:.cropBox)
    }
    private func choose() {
        let picker=NSOpenPanel()
        picker.allowedContentTypes=[.pdf,.image]
        picker.allowsMultipleSelection=false
        guard picker.runModal() == .OK,let url=picker.url else{return}
        let accessed=url.startAccessingSecurityScopedResource()
        defer {if accessed{url.stopAccessingSecurityScopedResource()}}
        select(url)
    }
    private func attach(_ image:NSImage,send:Bool) {
        guard let key=workflow.key,!busy,!workflow.busy else{return}
        let scale=1800/max(1,max(image.size.width,image.size.height))
        let size=CGSize(width:max(1,round(image.size.width*scale)),height:max(1,round(image.size.height*scale)))
        let renderer=ImageRenderer(content:MarkedPage(image:image,marks:current).frame(width:size.width,height:size.height))
        renderer.scale=1
        guard let bitmap=renderer.cgImage,let png=NSBitmapImageRep(cgImage:bitmap).representation(using:.png,properties:[:]) else{
            issue="Could not render the marked sheet.";return
        }
        let folder=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let file=folder.appendingPathComponent("Review-p\(page+1)-\(UUID().uuidString.prefix(6)).png")
        let request="Use the red markup in \(file.lastPathComponent) from \(stamp) and my comment. Marks express intent, not material. Review the change and stage a checked preview without applying it."
        busy=true;issue=""
        Task {
            defer {busy=false;try? FileManager.default.removeItem(at:folder)}
            do {
                try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
                try png.write(to:file,options:.atomic)
                _=try await DesktopWorkflowCommand.run(["action":"attach","project":key.project,"branch":key.branch,"filename":file.lastPathComponent],file:file)
                guard workflow.key==key else{issue="The marked sheet was attached to the previous project.";return}
                workflow.refresh()
                receipt=file.lastPathComponent+" saved in Brief"
                if send {submit(request)}
                else {comment+=(comment.isEmpty ? "":"\n")+"See "+file.lastPathComponent+" from "+stamp+"."}
            }catch{issue=error.localizedDescription}
        }
    }
    @ViewBuilder private var toolbar:some View {
        HStack {
            Button("Open PDF or image…"){ choose() }
            if !eligible.isEmpty {
                Menu("References"){
                    ForEach(eligible){ f in Button(f.filename){select(f.localFile,title:f.filename)} }
                }.fixedSize()
            }
            if let sketch {Button("Draw on CAD"){sketch()}}
            Spacer()
            if count>1 {
                Button {display(page-1)} label:{ Image(systemName:"chevron.left") }.disabled(page==0)
                Text("\(page+1) / \(count)").monospacedDigit()
                Button {display(page+1)} label:{ Image(systemName:"chevron.right") }.disabled(page+1>=count)
            }
        }
    }
    private func draw(_ picture:NSImage)->some View {
        GeometryReader { proxy in
            let size=proxy.size
            MarkedPage(image:picture,marks:current+(live.map{[$0]} ?? []))
                .contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance:1).onChanged{ g in
                    func point(_ p:CGPoint)->CGPoint {
                        CGPoint(x:min(1,max(0,p.x/max(1,size.width))),y:min(1,max(0,p.y/max(1,size.height))))
                    }
                    var stroke=live ?? PageMark(tool:tool,points:[point(g.startLocation)])
                    if tool != .pen && stroke.points.count>1 {stroke.points[1]=point(g.location)}
                    else if stroke.points.count<4096 {stroke.points.append(point(g.location))}
                    live=stroke
                }.onEnded{_ in
                    if let stroke=live {marks[page,default:[]].append(stroke)}
                    live=nil
                })
        }.aspectRatio(picture.size,contentMode:.fit).clipped().frame(maxWidth:.infinity,maxHeight:.infinity)
    }
    var body:some View {
        VStack(alignment:.leading,spacing:10){
            toolbar
            if let image {
                HStack {
                    Text(stamp).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Picker("Marker",selection:$tool){
                        ForEach([SketchStroke.Tool.pen,.oval,.arrow,.box,.line],id:\.self){kind in
                            Image(systemName:kind.symbol).tag(kind).help(kind.rawValue.capitalized)
                        }
                    }.labelsHidden().pickerStyle(.segmented).frame(width:188)
                    Button("Undo"){_ = marks[page]?.popLast()}.disabled(current.isEmpty)
                    Button("Clear"){ marks[page]=[] }.disabled(current.isEmpty)
                }
                draw(image).background(.quaternary,in:RoundedRectangle(cornerRadius:8))
                HStack{
                    Button("Attach page"){attach(image,send:false)}
                    Text("Attach each page to keep its marks.").font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    Button("Send page & preview"){attach(image,send:true)}.disabled(!canSend).buttonStyle(.borderedProminent)
                }
            } else {
                ContentUnavailableView("Annotate a drawing",systemImage:"pencil.and.scribble",
                    description:Text("Open a page, circle the feature or draw an arrow, then add your comment. Only pages you attach are added to the project."))
            }
            if !canSend {Text("Save a mission and at least one objective to send a goal-based preview.").font(.caption)}
            if !receipt.isEmpty {Text(receipt).font(.caption).foregroundStyle(.secondary)}
            if !issue.isEmpty {Text(issue).foregroundStyle(.red)}
            if busy {ProgressView("Saving the marked page…").controlSize(.small)}
        }.disabled(busy || workflow.busy)
    }
}
