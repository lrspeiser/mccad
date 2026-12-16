import AppKit
@preconcurrency import AVFoundation
import WebKit

/// Render the same offline replay used by the lab, without recording the user's screen.
@MainActor final class KitBotMovie: NSObject, WKNavigationDelegate {
    let view: WKWebView
    let seconds, width, height: Int
    let writer: AVAssetWriter
    let input: AVAssetWriterInput
    let adapter: AVAssetWriterInputPixelBufferAdaptor
    let folder: URL
    let fps: Int32 = 12
    var frame = 0

    init(folder: URL) throws {
        self.folder = folder
        let short = FileManager.default.fileExists(atPath: folder.appendingPathComponent("first5.json").path)
        seconds = short ? 10 : 24
        width = short ? 2400 : 1344
        height = short ? 1350 : 870
        view = WKWebView(frame:NSRect(x:0,y:0,width:short ? 1600 : 1344,height:short ? 900 : 870))
        let output = folder.appendingPathComponent("KitBot-\(UUID().uuidString.prefix(8)).mp4")
        writer = try AVAssetWriter(outputURL: output, fileType: .mp4)
        input = AVAssetWriterInput(mediaType: .video, outputSettings: [
            AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: width, AVVideoHeightKey: height,
            AVVideoCompressionPropertiesKey:[AVVideoAverageBitRateKey:short ? 10500000 : 4800000]])
        adapter = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput:input, sourcePixelBufferAttributes:[
            kCVPixelBufferPixelFormatTypeKey as String:kCVPixelFormatType_32BGRA,
            kCVPixelBufferWidthKey as String:width, kCVPixelBufferHeightKey as String:height])
        super.init()
        writer.add(input)
        guard writer.startWriting() else { throw writer.error ?? CocoaError(.fileWriteUnknown) }
        writer.startSession(atSourceTime:.zero)
        view.navigationDelegate = self
        let url = folder.appendingPathComponent("index.html")
        view.loadFileURL(url, allowingReadAccessTo:url)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { next() }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        Self.abort(error)
    }
    static func abort(_ error: Error?) -> Never {
        fputs((error?.localizedDescription ?? "Could not render replay.") + "\n",stderr)
        exit(1)
    }
    private func next() {
        if frame >= Int(fps)*seconds {
            input.markAsFinished()
            let file = writer.outputURL.path
            writer.endSession(atSourceTime:CMTime(seconds:Double(seconds),preferredTimescale:fps))
            let target = writer
            writer.finishWriting {
                if target.status == .completed { print(file); exit(0) }
                exit(1)
            }
            return
        }
        guard input.isReadyForMoreMediaData else {
            if writer.status == .failed { Self.abort(writer.error) }
            DispatchQueue.main.asyncAfter(deadline:.now()+0.02) { self.next() }
            return
        }
        let t = Double(frame)/Double(fps)
        let code = "document.body.classList.add('film');film(\(t));document.getElementById('play').textContent='Design replay';void 0"
        view.evaluateJavaScript(code) { _,error in
            if let error { Self.abort(error) }
            DispatchQueue.main.asyncAfter(deadline:.now()+(self.frame % (8*Int(self.fps)) == 0 ? 0.25 : 0.026)) {
                let config = WKSnapshotConfiguration()
                config.snapshotWidth = NSNumber(value:self.width)
                self.view.takeSnapshot(with:config) { picture,error in
                    guard let image = picture?.cgImage(forProposedRect:nil,context:nil,hints:nil) else { Self.abort(error) }
                    self.write(image)
                    self.frame += 1
                    self.next()
                }
            }
        }
    }
    private func write(_ image: CGImage) {
        var buffer:CVPixelBuffer?
        guard let pool = adapter.pixelBufferPool,
              CVPixelBufferPoolCreatePixelBuffer(nil,pool,&buffer) == kCVReturnSuccess,
              let pixel = buffer else { Self.abort(writer.error) }
        CVPixelBufferLockBaseAddress(pixel,[])
        guard let ctx = CGContext(data:CVPixelBufferGetBaseAddress(pixel),width:width,height:height,
                bitsPerComponent:8,bytesPerRow:CVPixelBufferGetBytesPerRow(pixel),
                space:CGColorSpaceCreateDeviceRGB(),bitmapInfo:CGBitmapInfo.byteOrder32Little.rawValue |
                CGImageAlphaInfo.premultipliedFirst.rawValue) else { Self.abort(nil) }
        ctx.draw(image,in:CGRect(x:0,y:0,width:CGFloat(width),height:CGFloat(height)))
        CVPixelBufferUnlockBaseAddress(pixel,[])
        guard adapter.append(pixel,withPresentationTime:CMTime(value:CMTimeValue(frame),timescale:fps))
            else { Self.abort(writer.error) }
    }
    static func render(_ path: String) -> Never {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        let folder = URL(fileURLWithPath:path,isDirectory:true)
        do {
            let movie = try KitBotMovie(folder:folder)
            DispatchQueue.main.asyncAfter(deadline:.now()+180) { abort(nil) }
            withExtendedLifetime(movie) { app.run() }
        } catch { abort(error) }
        exit(1)
    }
}
