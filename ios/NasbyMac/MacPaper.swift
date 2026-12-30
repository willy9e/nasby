import AppKit
import SwiftUI

// What's drawn on paper: the PDF made of scanned pages, and the stamps of Edit pages and Fill in form.

/// A Mac has no camera that finds a page's edges: pages come from pictures and files.
enum DocumentScanner {
    static let isAvailable = false

    enum Coordinator {
        /// One page per picture, each page the picture's own shape. Named for now: "Scan 2026-12-23 14.05.pdf".
        /// The pictures are asked for one at a time: twenty of them at once are more than the app may hold.
        static func pdf(of pages: Int, at date: Date = .now, page: (Int) throws -> NSImage) throws -> URL {
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let url = folder.appendingPathComponent("Scan \(ScanDraft.stamp(date)).pdf")
            var paper = CGRect(x: 0, y: 0, width: 612, height: 792)
            var trouble: Error?, points: CGFloat?
            if let context = CGContext(url as CFURL, mediaBox: &paper, nil) {
                for number in 0..<pages where trouble == nil {
                    autoreleasepool {
                        do {
                            let page = try page(number)
                            guard let whole = page.cgImage else { throw ScanPicture.Unreadable() }
                            let across = CGFloat(whole.width), down = CGFloat(whole.height)
                            // All of them by the first one's measure, as on the NAS: a small receipt among
                            // letters stays small
                            let each = points ?? 72 / dots(across)
                            points = each
                            var box = CGRect(x: 0, y: 0, width: across * each, height: down * each)
                            // JPEG inside the PDF keeps a ten-page scan to a few megabytes
                            let small = page.jpegData(compressionQuality: 0.7)
                                .flatMap { CGDataProvider(data: $0 as CFData) }
                                .flatMap { CGImage(jpegDataProviderSource: $0, decode: nil, shouldInterpolate: true, intent: .defaultIntent) }
                            context.beginPage(mediaBox: &box)
                            context.draw(small ?? whole, in: box)
                            context.endPage()
                        } catch {
                            trouble = error
                        }
                    }
                }
                context.closePDF()
            }
            // On a Mac that's full the file just ends somewhere, without a word. It's read once: the
            // pages it's made from are deleted on the strength of it
            if trouble == nil, CGPDFDocument(url as CFURL)?.numberOfPages != pages { trouble = CutShort() }
            if let trouble {
                try? FileManager.default.removeItem(at: folder)
                throw trouble
            }
            return url
        }

        private struct CutShort: LocalizedError {
            var errorDescription: String? { "The PDF couldn't be written to its end. There may be no room left on this Mac." }
        }

        /// How many dots of a page this wide go to the inch: the NAS takes a page to be about as wide as a letter.
        static func dots(_ across: CGFloat) -> CGFloat { min(400, max(150, (across / 8.5).rounded(.down))) }
    }
}

extension PdfTools {
    /// How every stamp is drawn: on nothing, in plain 8-bit color, which is what the NAS reads. What draws
    /// counts in points, from the top.
    private static func drawn(_ size: CGSize, scale: CGFloat, _ draw: (CGContext) -> Void) -> NSImage? {
        let wide = Int((size.width * scale).rounded(.up)), high = Int((size.height * scale).rounded(.up))
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let paper = CGContext(data: nil, width: wide, height: high, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        paper.translateBy(x: 0, y: CGFloat(high))
        paper.scaleBy(x: scale, y: -scale)
        draw(paper)
        return paper.makeImage().map { NSImage(cgImage: $0) }
    }

    /// Words as a picture with a clear background, the way the web app draws them: Helvetica,
    /// `points` tall, four dots to the point. Its size is in points.
    @MainActor static func words(_ text: String, points: Double) -> (image: String, w: Double, h: Double)? {
        let font = NSFont(name: "Helvetica", size: points) ?? .systemFont(ofSize: points)
        let look: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: NSColor(hex: typeInk)]
        let line = text as NSString
        let w = ceil(line.size(withAttributes: look).width) + 4, h = ceil(points * 1.3)
        guard w > 4, h > 0 else { return nil }
        // Fewer dots for a long line in big letters: the NAS takes no picture past twenty million
        let scale = min(4, (4_000_000 / (w * h)).squareRoot())
        let tall = font.ascender - font.descender + font.leading
        let picture = drawn(CGSize(width: w, height: h), scale: scale) { paper in
            let before = NSGraphicsContext.current
            NSGraphicsContext.current = NSGraphicsContext(cgContext: paper, flipped: true)
            line.draw(at: CGPoint(x: 2, y: (h - tall) / 2), withAttributes: look)
            NSGraphicsContext.current = before
        }
        return picture.flatMap(stamp).map { ($0, w, h) }
    }

    /// A signature as a picture with a clear background, cut to what was drawn with a little room
    /// around it. `ratio` is its width over its height.
    @MainActor static func signature(_ strokes: [[CGPoint]], line: CGFloat) -> (image: String, ratio: Double)? {
        let points = strokes.flatMap { $0 }
        guard let left = points.map(\.x).min(), let right = points.map(\.x).max(),
              let top = points.map(\.y).min(), let bottom = points.map(\.y).max() else { return nil }
        let room = line / 2 + 3
        let box = CGRect(x: left - room, y: top - room, width: right - left + 2 * room, height: bottom - top + 2 * room)
        let picture = drawn(box.size, scale: 3) { pen in
            pen.translateBy(x: -box.minX, y: -box.minY)
            pen.setStrokeColor(NSColor(hex: penInk).cgColor)
            pen.setLineWidth(line)
            pen.setLineCap(.round)
            pen.setLineJoin(.round)
            for stroke in strokes {
                guard let first = stroke.first else { continue }
                pen.move(to: first)
                // A click is a dot
                if stroke.count == 1 { pen.addLine(to: first) }
                for point in stroke.dropFirst() { pen.addLine(to: point) }
            }
            pen.strokePath()
        }
        return picture.flatMap(stamp).map { ($0, box.width / box.height) }
    }
}
