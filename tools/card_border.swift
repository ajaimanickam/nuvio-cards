import Foundation
import CoreGraphics
import CoreImage
import ImageIO
import UniformTypeIdentifiers
import AppKit

// Usage: card_border <input_png> <output_png> <r> <g> <b> <glow_width> <hairline_width>
let args = CommandLine.arguments
guard args.count >= 8 else {
    print("Usage: card_border <input> <output> <r> <g> <b> <glow_width> <hairline_width>")
    exit(1)
}
let inputPath = args[1]
let outputPath = args[2]
let r = CGFloat(Double(args[3])!) / 255.0
let g = CGFloat(Double(args[4])!) / 255.0
let b = CGFloat(Double(args[5])!) / 255.0
let glowWidth = CGFloat(Double(args[6])!)
let hairlineWidth = CGFloat(Double(args[7])!)

guard let inputImg = NSImage(contentsOfFile: inputPath),
      let inputCG = inputImg.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    print("Failed to load input image"); exit(1)
}
let w = inputCG.width
let h = inputCG.height
let colorSpace = CGColorSpaceCreateDeviceRGB()

// Layer 1: base image
guard let baseCtx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { exit(1) }
baseCtx.draw(inputCG, in: CGRect(x: 0, y: 0, width: CGFloat(w), height: CGFloat(h)))
guard let baseImage = baseCtx.makeImage() else { exit(1) }

// Layer 2: glow stroke (to be blurred), drawn on transparent canvas
guard let glowCtx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { exit(1) }
let cornerRadius: CGFloat = CGFloat(w) * 0.032
let glowInset = glowWidth
let glowRect = CGRect(x: glowInset, y: glowInset, width: CGFloat(w) - glowInset * 2, height: CGFloat(h) - glowInset * 2)
let glowPath = CGPath(roundedRect: glowRect, cornerWidth: cornerRadius, cornerHeight: cornerRadius, transform: nil)
glowCtx.setStrokeColor(CGColor(red: r, green: g, blue: b, alpha: 0.95))
glowCtx.setLineWidth(glowWidth * 1.6)
glowCtx.addPath(glowPath)
glowCtx.strokePath()
guard let glowImageRaw = glowCtx.makeImage() else { exit(1) }

// Blur the glow layer using CoreImage Gaussian blur
let ciContext = CIContext()
let ciGlow = CIImage(cgImage: glowImageRaw)
guard let blurFilter = CIFilter(name: "CIGaussianBlur") else { exit(1) }
blurFilter.setValue(ciGlow, forKey: kCIInputImageKey)
blurFilter.setValue(glowWidth * 0.7, forKey: kCIInputRadiusKey)
guard let blurredCI = blurFilter.outputImage else { exit(1) }
let fullRect = CGRect(x: 0, y: 0, width: w, height: h)
guard let blurredCG = ciContext.createCGImage(blurredCI, from: fullRect) else { exit(1) }

// Layer 3: thin crisp hairline at the very edge
guard let hairlineCtx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { exit(1) }
let hairlineInset = hairlineWidth / 2 + 2
let hairlineRect = CGRect(x: hairlineInset, y: hairlineInset, width: CGFloat(w) - hairlineInset * 2, height: CGFloat(h) - hairlineInset * 2)
let hairlinePath = CGPath(roundedRect: hairlineRect, cornerWidth: cornerRadius, cornerHeight: cornerRadius, transform: nil)
hairlineCtx.setStrokeColor(CGColor(red: 1, green: 1, blue: 1, alpha: 0.9))
hairlineCtx.setLineWidth(hairlineWidth)
hairlineCtx.addPath(hairlinePath)
hairlineCtx.strokePath()
guard let hairlineImage = hairlineCtx.makeImage() else { exit(1) }

// Composite: base -> blurred glow -> hairline
guard let finalCtx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { exit(1) }
finalCtx.draw(baseImage, in: fullRect)
finalCtx.draw(blurredCG, in: fullRect)
finalCtx.draw(hairlineImage, in: fullRect)

guard let outImage = finalCtx.makeImage() else { exit(1) }
guard let dest = CGImageDestinationCreateWithURL(URL(fileURLWithPath: outputPath) as CFURL, UTType.png.identifier as CFString, 1, nil) else { exit(1) }
CGImageDestinationAddImage(dest, outImage, nil)
CGImageDestinationFinalize(dest)
print("Wrote \(outputPath)")
