import SwiftUI
@preconcurrency import AVFoundation

/// The interactive player, a single MCP frame and MP4 export share the same rigs and clock.
@MainActor enum MotionMovie {
    static let duration = 16.0
    private static let fps: Int32 = 24
    private static let width = 1600, height = 1200

    static func frame(_ rigs:[MotionRig], at t:Double) throws -> CGImage {
        let view = VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("OUTPACE").font(.headline.bold()).tracking(2).foregroundStyle(OutpacePalette.teal)
                Text(" /  Concept motion").font(.title2.bold())
                Spacer()
                Text("Simulate").font(.callout).foregroundStyle(.secondary)
            }
            MotionMeter(value:t,color:OutpacePalette.teal)
            MotionFrame(rigs:rigs,t:t,quality:true).frame(maxWidth:rigs.count==1 ? 480:960).frame(maxWidth:.infinity)
            Spacer(minLength:0)
            Text("Illustrative motion and timing   •   Forces, fit and performance unverified")
                .font(.callout).foregroundStyle(.secondary)
        }.padding(20).frame(width:1000,height:750,alignment:.topLeading)
            .foregroundStyle(Color.white).background(OutpacePalette.surface)
            .environment(\.colorScheme,.dark)
        let renderer = ImageRenderer(content:view)
        renderer.scale = 1.6
        guard let image = renderer.cgImage, image.width == width, image.height == height else {
            throw ReviewError.invalid("Could not draw the motion comparison.")
        }
        return image
    }

    static func render(_ rigs:[MotionRig]) async throws -> Data {
        let url=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString+".mp4")
        defer {try? FileManager.default.removeItem(at:url)}
        let writer=try AVAssetWriter(outputURL:url,fileType:.mp4)
        let input=AVAssetWriterInput(mediaType:.video,outputSettings:[
            AVVideoCodecKey:AVVideoCodecType.h264,AVVideoWidthKey:width,AVVideoHeightKey:height,
            AVVideoCompressionPropertiesKey:[AVVideoAverageBitRateKey:5000000]])
        let adapter=AVAssetWriterInputPixelBufferAdaptor(assetWriterInput:input,sourcePixelBufferAttributes:[
            kCVPixelBufferPixelFormatTypeKey as String:kCVPixelFormatType_32BGRA,
            kCVPixelBufferWidthKey as String:width,kCVPixelBufferHeightKey as String:height])
        writer.add(input)
        guard writer.startWriting() else {throw writer.error ?? CocoaError(.fileWriteUnknown)}
        writer.startSession(atSourceTime:.zero)
        defer {if writer.status == .writing {writer.cancelWriting()}}
        let count=Int(duration)*Int(fps)
        for i in 0..<count {
            try Task.checkCancellation()
            let deadline = ContinuousClock.now.advanced(by:.seconds(10))
            while !input.isReadyForMoreMediaData {
                guard writer.status == .writing, ContinuousClock.now < deadline else {
                    throw writer.error ?? CocoaError(.fileWriteUnknown)
                }
                try await Task.sleep(for:.milliseconds(5))
            }
            try autoreleasepool {
                let image=try frame(rigs,at:Double(i)/Double(count-1))
                var buffer:CVPixelBuffer?
                guard let pool=adapter.pixelBufferPool,
                      CVPixelBufferPoolCreatePixelBuffer(nil,pool,&buffer)==kCVReturnSuccess,
                      let pixel=buffer else {throw CocoaError(.fileWriteUnknown)}
                CVPixelBufferLockBaseAddress(pixel,[])
                let ctx=CGContext(data:CVPixelBufferGetBaseAddress(pixel),width:width,height:height,
                        bitsPerComponent:8,bytesPerRow:CVPixelBufferGetBytesPerRow(pixel),
                        space:CGColorSpace(name:CGColorSpace.sRGB)!,bitmapInfo:CGBitmapInfo.byteOrder32Little.rawValue |
                        CGImageAlphaInfo.premultipliedFirst.rawValue)
                ctx?.draw(image,in:CGRect(x:0,y:0,width:width,height:height))
                CVPixelBufferUnlockBaseAddress(pixel,[])
                guard ctx != nil,adapter.append(pixel,withPresentationTime:CMTime(value:Int64(i),timescale:fps))
                    else {throw writer.error ?? CocoaError(.fileWriteUnknown)}
            }
            await Task.yield()
        }
        input.markAsFinished()
        writer.endSession(atSourceTime:CMTime(value:Int64(count),timescale:fps))
        await writer.finishWriting()
        guard writer.status == .completed else {throw writer.error ?? CocoaError(.fileWriteUnknown)}
        return try Data(contentsOf:url)
    }
}
