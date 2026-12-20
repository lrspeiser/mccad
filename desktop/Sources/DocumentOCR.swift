import Foundation
import CoreGraphics
import Vision

enum DocumentOCR {
    static let maxReferenceBytes = 64 * 1024 * 1024
    // OCR runs out of process, offline. Only rasterize pages which need recognition.
    static func read(_ numbers: [String]) throws {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        guard data.count <= maxReferenceBytes, numbers.count <= 600,
              let provider = CGDataProvider(data: data as CFData),
              let document = CGPDFDocument(provider) else { throw CocoaError(.fileReadCorruptFile) }
        var rows = [[String:Any]]()
        for value in numbers {
            guard let n = Int(value), n > 0, n <= document.numberOfPages,
                  let page = document.page(at:n) else { throw CocoaError(.fileReadCorruptFile) }
            let row: [String:Any] = autoreleasepool {
                var result:[String:Any] = ["page":n, "status":"unreadable"]
                let box = page.getBoxRect(.cropBox)
                let rotated = page.rotationAngle % 180 != 0
                let w = rotated ? box.height : box.width
                let h = rotated ? box.width : box.height
                guard w.isFinite, h.isFinite, w>0, h>0 else { return result }
                let ratio = 2600/max(w,h)
                guard ratio.isFinite else { return result }
                let width = max(1, Int((w*ratio).rounded())), height = max(1,Int((h*ratio).rounded()))
                guard let ctx = CGContext(data:nil,width:width,height:height,bitsPerComponent:8,bytesPerRow:width,
                    space:CGColorSpaceCreateDeviceGray(),bitmapInfo:CGImageAlphaInfo.none.rawValue) else { return result }
                let area = CGRect(x:0,y:0,width:width,height:height)
                ctx.setFillColor(gray:1,alpha:1)
                ctx.fill(area)
                ctx.concatenate(page.getDrawingTransform(.cropBox,rect:area,rotate:0,preserveAspectRatio:true))
                ctx.drawPDFPage(page)
                guard let pixels = ctx.data, let image = ctx.makeImage() else { return result }
                let bytes = UnsafeBufferPointer(start:pixels.assumingMemoryBound(to:UInt8.self),count:width*height)
                if !bytes.contains(where: { $0 < 250 }) {
                    result["status"]="blank"
                    return result
                }
                let request = VNRecognizeTextRequest()
                request.recognitionLevel = .accurate
                request.usesLanguageCorrection = false
                request.recognitionLanguages = ["en-US"]
                do {
                    try VNImageRequestHandler(cgImage:image,options:[:]).perform([request])
                    let words = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
                    let text = words.joined(separator:"\n")
                    if !text.isEmpty {
                        result["status"]="ocr"
                        result["text"]=text
                    }
                } catch { return result }
                return result
            }
            rows.append(row)
        }
        FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: rows))
    }
}
