// Draws the app icon: the TwistClip logo on the dark tile that Mac icons sit on.
// Usage: icon <out.png>
import AppKit

let side = 1024
let image = NSBitmapImageRep(
    bitmapDataPlanes: nil, pixelsWide: side, pixelsHigh: side, bitsPerSample: 8, samplesPerPixel: 4,
    hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: image)
let c = NSGraphicsContext.current!.cgContext
c.translateBy(x: 0, y: 1024)
c.scaleBy(x: 1, y: -1)
let ink = CGColor(srgbRed: 0x0A / 255, green: 0x0A / 255, blue: 0x0C / 255, alpha: 1)

// Apple's grid: an 824 point tile in the middle of 1024.
let tile = CGPath(roundedRect: CGRect(x: 100, y: 100, width: 824, height: 824), cornerWidth: 185, cornerHeight: 185, transform: nil)
c.addPath(tile)
c.setFillColor(ink)
c.fillPath()
c.addPath(tile)
c.clip()

// The logo of apps/api/static/favicon.svg, which is 64 wide.
let scale: CGFloat = 10
c.translateBy(x: 512 - 32 * scale, y: 512 - 32 * scale)
c.scaleBy(x: scale, y: scale)
c.setFillColor(CGColor(gray: 1, alpha: 1))
c.fillEllipse(in: CGRect(x: 4, y: 4, width: 56, height: 56))
c.setStrokeColor(ink)
c.setFillColor(ink)
c.setLineJoin(.round)
c.setLineWidth(3)
c.addLines(between: [CGPoint(x: 25, y: 23), CGPoint(x: 43, y: 32), CGPoint(x: 25, y: 41)])
c.closePath()
c.drawPath(using: .fillStroke)
c.setLineWidth(4)
c.move(to: CGPoint(x: 2, y: 41))
c.addCurve(to: CGPoint(x: 62, y: 23), control1: CGPoint(x: 22, y: 58), control2: CGPoint(x: 40, y: 6))
c.strokePath()

NSGraphicsContext.current!.flushGraphics()
try! image.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
