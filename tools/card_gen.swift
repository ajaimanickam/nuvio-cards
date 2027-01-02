import Foundation
import CoreGraphics
import CoreText
import ImageIO
import UniformTypeIdentifiers
import AppKit

// Usage: card_gen <input_jpg> <output_png> <line1> <line2_or_empty> <subtitle>
let args = CommandLine.arguments
guard args.count >= 6 else {
    print("Usage: card_gen <input> <output> <line1> <line2> <subtitle>")
    exit(1)
}
let inputPath = args[1]
let outputPath = args[2]
let line1 = args[3]
let line2 = args[4]
let subtitle = args[5]

let canvasW = 1000
let canvasH = 1500

guard let inputImg = NSImage(contentsOfFile: inputPath),
      let inputCG = inputImg.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    print("Failed to load input image")
    exit(1)
}

let colorSpace = CGColorSpaceCreateDeviceRGB()
guard let ctx = CGContext(data: nil, width: canvasW, height: canvasH, bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else {
    print("Failed to create context")
    exit(1)
}

// Fill black background first
ctx.setFillColor(CGColor(red: 0, green: 0, blue: 0, alpha: 1))
ctx.fill(CGRect(x: 0, y: 0, width: CGFloat(canvasW), height: CGFloat(canvasH)))

// Draw the source image scaled/cropped to cover canvas (center-crop)
let srcW = CGFloat(inputCG.width)
let srcH = CGFloat(inputCG.height)
let targetAspect = CGFloat(canvasW) / CGFloat(canvasH)
let srcAspect = srcW / srcH

var drawW = CGFloat(canvasW)
var drawH = CGFloat(canvasH)
if srcAspect > targetAspect {
    // source wider than target -> fit height, crop width
    drawH = CGFloat(canvasH)
    drawW = srcW * (drawH / srcH)
} else {
    drawW = CGFloat(canvasW)
    drawH = srcH * (drawW / srcW)
}
let drawX = (CGFloat(canvasW) - drawW) / 2
let drawY = (CGFloat(canvasH) - drawH) / 2

// CGContext is flipped relative to NSImage coordinate; CG origin bottom-left matches well for images already
ctx.draw(inputCG, in: CGRect(x: drawX, y: drawY, width: drawW, height: drawH))

// Draw bottom gradient (dark at bottom, transparent above), CG y=0 is bottom
let gradientColors = [CGColor(red: 0, green: 0, blue: 0, alpha: 0.0), CGColor(red: 0, green: 0, blue: 0, alpha: 0.92)] as CFArray
guard let gradient = CGGradient(colorsSpace: colorSpace, colors: gradientColors, locations: [0.0, 1.0]) else {
    print("gradient fail"); exit(1)
}
// gradient from y=550 (top of gradient zone) down to y=0 (bottom, darkest)
ctx.drawLinearGradient(gradient, start: CGPoint(x: 500, y: 560), end: CGPoint(x: 500, y: 0), options: [])

// Also add a subtle overall darken at very top for text legibility safety (optional, skip)

// Text drawing: CoreText. Note CG context for images is NOT flipped by default here (we used raw CGContext, y-up).
// We'll position text using y-up coordinates: bottom of canvas is y=0.

func drawText(_ text: String, fontSize: CGFloat, bold: Bool, color: CGColor, x: CGFloat, baselineY: CGFloat, tracking: CGFloat = 0.0) {
    let fontName = bold ? "Arial-BoldMT" : "ArialMT"
    guard let font = CTFontCreateWithName(fontName as CFString, fontSize, nil) as CTFont? else { return }
    let attrs: [NSAttributedString.Key: Any] = [
        .font: font,
        .foregroundColor: color,
        .kern: tracking,
    ]
    let attrStr = NSAttributedString(string: text, attributes: attrs)
    let line = CTLineCreateWithAttributedString(attrStr)
    ctx.textPosition = CGPoint(x: x, y: baselineY)
    CTLineDraw(line, ctx)
}

let white = CGColor(red: 1, green: 1, blue: 1, alpha: 1)
let whiteDim = CGColor(red: 1, green: 1, blue: 1, alpha: 0.75)

// Two name lines near bottom, subtitle below
var y: CGFloat = 220
if !line2.isEmpty {
    drawText(line2, fontSize: 66, bold: true, color: white, x: 60, baselineY: 160)
    drawText(line1, fontSize: 66, bold: true, color: white, x: 60, baselineY: 160 + 78)
    y = 160 - 70
} else {
    drawText(line1, fontSize: 66, bold: true, color: white, x: 60, baselineY: 160)
    y = 160 - 70
}
drawText(subtitle.uppercased(), fontSize: 26, bold: false, color: whiteDim, x: 60, baselineY: y, tracking: 2.5)

guard let outImage = ctx.makeImage() else {
    print("Failed to render output image")
    exit(1)
}

guard let dest = CGImageDestinationCreateWithURL(URL(fileURLWithPath: outputPath) as CFURL, UTType.png.identifier as CFString, 1, nil) else {
    print("Failed to create image destination")
    exit(1)
}
CGImageDestinationAddImage(dest, outImage, nil)
CGImageDestinationFinalize(dest)
print("Wrote \(outputPath)")
