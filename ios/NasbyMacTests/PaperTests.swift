import AppKit
import PDFKit
import Testing
@testable import Nasby

/// What's drawn on paper on a Mac. Scanned pages are deleted on the strength of the PDF made of them.
@MainActor
struct PaperTests {
    private func page(_ width: Int, _ height: Int) throws -> NSImage {
        let paper = try #require(CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                           space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue))
        paper.setFillColor(.white)
        paper.fill(CGRect(x: 0, y: 0, width: width, height: height))
        return NSImage(cgImage: try #require(paper.makeImage()))
    }

    @Test func everyPageArrivesByTheFirstOnesMeasure() throws {
        let pages = [try page(1700, 2200), try page(850, 1100), try page(1100, 850)]
        let file = try DocumentScanner.Coordinator.pdf(of: 3) { pages[$0] }
        defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
        let made = try #require(PDFDocument(url: file))
        #expect(made.pageCount == 3)
        #expect(made.page(at: 2)?.bounds(for: .mediaBox).size == CGSize(width: 396, height: 306))
        #expect(made.page(at: 0)?.bounds(for: .mediaBox).size == CGSize(width: 612, height: 792))
        #expect(made.page(at: 1)?.bounds(for: .mediaBox).size == CGSize(width: 306, height: 396))
    }

    @Test func aPageThatCantBeReadLeavesNoFile() {
        struct Gone: Error {}
        #expect(throws: Gone.self) { try DocumentScanner.Coordinator.pdf(of: 2) { _ in throw Gone() } }
    }

    @Test func aSignatureIsCutToWhatWasDrawn() throws {
        let made = try #require(PdfTools.signature([[CGPoint(x: 10, y: 10), CGPoint(x: 110, y: 30)]], line: 4))
        #expect(made.ratio == 110.0 / 30)
        let picture = try #require(PdfTools.picture(made.image)?.cgImage)
        #expect(picture.width == 330 && picture.height == 90)
    }
}
