import AppKit
import SwiftUI
import Testing
@testable import Nasby

/// The stand-ins for what an iPhone has and a Mac hasn't.
@MainActor
struct OnAMacTests {
    @Test func aPictureKeepsItsDotsThroughJPEG() throws {
        let paper = try #require(CGContext(data: nil, width: 300, height: 200, bitsPerComponent: 8, bytesPerRow: 0,
                                           space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue))
        // Said to be meant half as large, as a photo off a sharp screen is, or as large as it is, or much smaller:
        // whichever screen this Mac has, one of them isn't what that screen would say
        let dots = try #require(paper.makeImage())
        for scale: CGFloat in [1, 2, 4] {
            #expect(NSImage(cgImage: dots, size: NSSize(width: 300 / scale, height: 200 / scale)).scale == scale)
        }
        let picture = NSImage(cgImage: dots, size: NSSize(width: 150, height: 100))
        let again = try #require(picture.jpegData(compressionQuality: 0.8).flatMap(NSImage.init(data:))?.cgImage)
        #expect(again.width == 300 && again.height == 200)
    }

    @Test func aColorGoesThereAndBack() {
        for hex in [0x000000, 0xFFFFFF, 0x5A5FB0, 0x12AB7F] {
            #expect(Color(hex: UInt32(hex)).hex == UInt32(hex))
        }
    }

    @Test func aColorOfBothModesAnswersForTheModeItsDrawnIn() throws {
        let color = NSColor(Theme.ink)
        func shade(_ name: NSAppearance.Name) throws -> CGFloat {
            var bright: CGFloat = 0
            try #require(NSAppearance(named: name)).performAsCurrentDrawingAppearance {
                bright = color.usingColorSpace(.sRGB)?.brightnessComponent ?? -1
            }
            return bright
        }
        #expect(try shade(.aqua) < 0.5)
        #expect(try shade(.darkAqua) > 0.5)
        #expect(try shade(.accessibilityHighContrastAqua) < 0.5)
        #expect(try shade(.accessibilityHighContrastDarkAqua) > 0.5)
    }
}
