import Foundation
import CoreGraphics
import CoreText
import ImageIO
import UniformTypeIdentifiers
import AppKit

// Usage: card_gen_landscape <input_jpg> <output_png> <title> <subtitle>
let args = CommandLine.arguments
guard args.count >= 5 else {
    print("Usage: card_gen_landscape <input> <output> <title> <subtitle>")
    exit(1)
}
let inputPath = args[1]
let outputPath = args[2]
let title = args[3]
let subtitle = args[4]

let canvasW = 2560
let canvasH = 1440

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

ctx.setFillColor(CGColor(red: 0, green: 0, blue: 0, alpha: 1))
ctx.fill(CGRect(x: 0, y: 0, width: CGFloat(canvasW), height: CGFloat(canvasH)))

let srcW = CGFloat(inputCG.width)
let srcH = CGFloat(inputCG.height)
let targetAspect = CGFloat(canvasW) / CGFloat(canvasH)
let srcAspect = srcW / srcH

var drawW = CGFloat(canvasW)
var drawH = CGFloat(canvasH)
if srcAspect > targetAspect {
    drawH = CGFloat(canvasH)
    drawW = srcW * (drawH / srcH)
} else {
    drawW = CGFloat(canvasW)
    drawH = srcH * (drawW / srcW)
}
let drawX = (CGFloat(canvasW) - drawW) / 2
let drawY = (CGFloat(canvasH) - drawH) / 2
ctx.draw(inputCG, in: CGRect(x: drawX, y: drawY, width: drawW, height: drawH))

// Bottom gradient for text legibility
let gradientColors = [CGColor(red: 0, green: 0, blue: 0, alpha: 0.0), CGColor(red: 0, green: 0, blue: 0, alpha: 0.88)] as CFArray
guard let gradient = CGGradient(colorsSpace: colorSpace, colors: gradientColors, locations: [0.0, 1.0]) else {
    print("gradient fail"); exit(1)
}
ctx.drawLinearGradient(gradient, start: CGPoint(x: CGFloat(canvasW) / 2, y: 520), end: CGPoint(x: CGFloat(canvasW) / 2, y: 0), options: [])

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
let coral = CGColor(red: 228.0/255.0, green: 103.0/255.0, blue: 103.0/255.0, alpha: 1)

// Left accent bar (matching the Action/Genres reference look) + title + subtitle
ctx.setFillColor(white)
ctx.fill(CGRect(x: 150, y: 150, width: 6, height: 190))

drawText(title.uppercased(), fontSize: 90, bold: true, color: white, x: 180, baselineY: 230)
drawText(subtitle.uppercased(), fontSize: 34, bold: true, color: coral, x: 180, baselineY: 160, tracking: 1.5)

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
