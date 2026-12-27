import Foundation
import PDFKit
import Vision

let limit = 64 * 1024
let scanLimit = 4
let data = FileHandle.standardInput.readDataToEndOfFile()
guard let document = PDFDocument(data: data), !document.isLocked,
      (1...20).contains(document.pageCount) else { exit(1) }
if CommandLine.arguments.dropFirst().elementsEqual(["--validate-only"]) { exit(0) }

func recognize(_ page: PDFPage) throws -> String? {
    guard let source = page.pageRef else { return nil }
    let box = source.getBoxRect(.cropBox)
    let rotated = source.rotationAngle % 180 != 0
    let width = rotated ? box.height : box.width
    let height = rotated ? box.width : box.height
    let longestSide = max(width, height)
    guard (1...14400).contains(width), (1...14400).contains(height) else { return nil }
    let pixelsWide = max(1, Int((width / longestSide * 2048).rounded()))
    let pixelsHigh = max(1, Int((height / longestSide * 2048).rounded()))
    guard let context = CGContext(data: nil, width: pixelsWide, height: pixelsHigh,
                                  bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceGray(),
                                  bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return nil }
    let bounds = CGRect(x: 0, y: 0, width: pixelsWide, height: pixelsHigh)
    context.setFillColor(gray: 1, alpha: 1)
    context.fill(bounds)
    context.scaleBy(x: CGFloat(pixelsWide) / width, y: CGFloat(pixelsHigh) / height)
    let pageBounds = CGRect(x: 0, y: 0, width: width, height: height)
    context.concatenate(source.getDrawingTransform(.cropBox, rect: pageBounds, rotate: 0,
                                                   preserveAspectRatio: true))
    context.drawPDFPage(source)
    guard let image = context.makeImage() else { return nil }

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: image).perform([request])
    return request.results?.compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
}

var text = Data()
var scannedPages = 0
for index in 0..<document.pageCount {
    guard let page = document.page(at: index) else { exit(1) }
    var content = page.string?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
    if content.isEmpty {
        scannedPages += 1
        guard scannedPages <= scanLimit, let recognized = try? recognize(page) else { exit(1) }
        content = recognized.trimmingCharacters(in: .whitespacesAndNewlines)
    }
    guard !content.isEmpty, !content.utf8.contains(0) else { exit(1) }
    let separator = index == 0 ? "" : "\n\n"
    guard text.count + separator.utf8.count + content.utf8.count <= limit else { exit(1) }
    text.append(contentsOf: separator.utf8)
    text.append(contentsOf: content.utf8)
}
FileHandle.standardOutput.write(text)
