// Produce an image-only copy of the one-page synthetic PDF used by native smoke.
import CoreGraphics
import Foundation

let input = URL(fileURLWithPath: CommandLine.arguments[1])
let output = URL(fileURLWithPath: CommandLine.arguments[2])
guard let document = CGPDFDocument(input as CFURL), let page = document.page(at: 1),
      let bitmap = CGContext(data: nil, width: 800, height: 320,
                             bitsPerComponent: 8, bytesPerRow: 0,
                             space: CGColorSpaceCreateDeviceGray(),
                             bitmapInfo: CGImageAlphaInfo.none.rawValue) else { exit(1) }
let pixels = CGRect(x: 0, y: 0, width: 800, height: 320)
bitmap.setFillColor(gray: 1, alpha: 1)
bitmap.fill(pixels)
bitmap.scaleBy(x: 4, y: 4)
withExtendedLifetime(document) {
    bitmap.drawPDFPage(page)
}

var paper = page.getBoxRect(.mediaBox)
guard let image = bitmap.makeImage(),
      let pdf = CGContext(output as CFURL, mediaBox: &paper, nil) else { exit(1) }
pdf.beginPDFPage(nil)
pdf.draw(image, in: paper)
pdf.endPDFPage()
pdf.closePDF()
