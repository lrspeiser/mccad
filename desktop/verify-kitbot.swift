// Usage: swift desktop/verify-kitbot.swift /path/to/KitBot.mp4 /output/folder
import AppKit
import AVFoundation
import Foundation

let args = CommandLine.arguments
guard args.count == 3 else { fatalError("Supply a movie and a preview folder.") }
let url = URL(fileURLWithPath:args[1])
let folder = URL(fileURLWithPath:args[2],isDirectory:true)
try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true)
let asset = AVURLAsset(url:url)
let duration = try await asset.load(.duration)
let short = abs(duration.seconds-10)<0.1
guard short || abs(duration.seconds-24)<0.1 else { fatalError("Incomplete KitBot replay.") }
let gen = AVAssetImageGenerator(asset:asset)
gen.requestedTimeToleranceBefore = .zero
gen.requestedTimeToleranceAfter = .zero
gen.maximumSize = CGSize(width:short ? 1600:1000,height:1000)
var frames = Set<Data>()
for t in (short ? [0, 2, 5, 9] : [1,6,13,21]) {
    let (image,_) = try await gen.image(at:CMTime(seconds:Double(t),preferredTimescale:12))
    guard let png = NSBitmapImageRep(cgImage:image).representation(using:.png,properties:[:]) else {
        fatalError("Frame extraction failed.")
    }
    guard png.count>15000, frames.insert(png).inserted else { fatalError("Blank or repeated frame.") }
    try png.write(to:folder.appendingPathComponent("preview-\(t).png"))
}
print("\(duration.seconds) s, \(frames.count) distinct frames")
