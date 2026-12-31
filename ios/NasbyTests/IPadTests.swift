import SwiftUI
import XCTest
@testable import Nasby

/// The same app on an iPad: what it's built for, how wide its pages are, and what it calls the device in the hand.
@MainActor
final class IPadTests: XCTestCase {
    /// Both kinds of device, an iPad held any way, and one window: how wide a page is, is kept once for the app, and a second
    /// window of another size would spoil the first one's layout.
    func testTheAppIsBuiltForAnIPadInOneWindow() throws {
        // As it's written: what iOS hands out leaves out what's only for the other device
        let file = try XCTUnwrap(Bundle.main.url(forResource: "Info", withExtension: "plist"))
        let info = try XCTUnwrap(NSDictionary(contentsOf: file) as? [String: Any])
        XCTAssertEqual(info["UIDeviceFamily"] as? [Int], [1, 2])
        XCTAssertEqual(Set(info["UISupportedInterfaceOrientations~ipad"] as? [String] ?? []),
                       ["UIInterfaceOrientationPortrait", "UIInterfaceOrientationPortraitUpsideDown",
                        "UIInterfaceOrientationLandscapeLeft", "UIInterfaceOrientationLandscapeRight"])
        let scenes = try XCTUnwrap(info["UIApplicationSceneManifest"] as? [String: Any])
        XCTAssertEqual(scenes["UIApplicationSupportsMultipleScenes"] as? Bool, false)
    }

    /// An iPad on its side is 1376 points wide: a page has all of that, and stops where nothing is that wide.
    func testAPageHasTheWholeWidthOfAnIPad() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        for (width, page) in [(1376.0, 1376.0), (1600, 1400)] {
            final class Seen { var width: CGFloat = 0 }
            let seen = Seen(), window = UIWindow(windowScene: scene)
            window.frame = CGRect(x: 0, y: 0, width: width, height: 900)
            let host = UIHostingController(rootView: Color.clear.onGeometryChange(for: CGFloat.self) { $0.size.width } action: { seen.width = $0 }.pageWidth())
            host.safeAreaRegions = []
            window.rootViewController = host
            window.makeKeyAndVisible()
            defer { window.isHidden = true; window.rootViewController = nil }
            for _ in 0..<50 where seen.width != page { try await Task.sleep(for: .milliseconds(100)) }
            XCTAssertEqual(seen.width, page, "in a window \(width) wide")
        }
        XCTAssertEqual(Upkeep.Scroll { EmptyView() }.most, Space.widest)
    }

    /// A phone is folded, or iOS lays the page out wider for a moment while it's in the background: Photos gets narrower again.
    func testTheTimelineGetsNarrowerAgain() async throws {
        final class Seen { var month: CGRect? }
        let timeline = Timeline(), seen = Seen()
        timeline.set([PhotoMonth(month: "2026-12", n: 24)])
        let page = TimelineScroll(model: timeline, size: .nearest(0), want: { _ in }, month: .constant(0)) {
            Text("Above").frame(maxWidth: .infinity)
        } tile: { _, _, _ in
            Color.clear
        } heading: { _ in
            Color.clear.onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { seen.month = $0 }
        } foot: {
            EmptyView()
        }
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), host = UIHostingController(rootView: page)
        host.safeAreaRegions = []
        window.rootViewController = host
        defer { window.isHidden = true; window.rootViewController = nil }
        for width in [400.0, 900, 400] {
            window.frame = CGRect(x: 0, y: 0, width: width, height: 700)
            window.makeKeyAndVisible()
            func fits() -> Bool { seen.month.map { $0.minX >= 0 && $0.maxX <= width && $0.width > width - 80 } ?? false }
            for _ in 0..<40 where !fits() { try await Task.sleep(for: .milliseconds(50)) }
            XCTAssertTrue(fits(), "\(width) wide: \(String(describing: seen.month))")
        }
    }

    /// Search's "File type" fills the row beside the searches, and takes two columns at the least.
    func testFileTypeTakesWhatTheOtherCardsLeave() {
        /// How wide the last card is, in columns, beside cards of one each.
        func columns(of lanes: Int, beside others: Int) -> Int {
            let each = 300.0, spacing = 14.0, width = Double(lanes) * (each + spacing) - spacing
            let frames = CardColumns.frames(Array(repeating: 1, count: others) + [CardColumns.rest(atLeast: 2)],
                                            lanes: CardColumns.lanes(in: width, least: each, spacing: spacing), spacing: spacing) { _, _ in 100 }
            return Int(((frames[others].width + spacing) / (each + spacing)).rounded())
        }
        XCTAssertEqual(columns(of: 4, beside: 0), 4, "alone")
        XCTAssertEqual(columns(of: 4, beside: 1), 3, "beside the recent searches")
        XCTAssertEqual(columns(of: 4, beside: 2), 2, "beside the saved ones too")
        XCTAssertEqual(columns(of: 3, beside: 0), 3, "alone on an open iPhone Duo")
        XCTAssertEqual(columns(of: 3, beside: 1), 2)
        XCTAssertEqual(columns(of: 3, beside: 2), 2, "never fewer than two: under one of them")
        XCTAssertEqual(columns(of: 2, beside: 1), 2)
    }

    func testTheDeviceIsCalledWhatItIs() {
        XCTAssertEqual(ThisDevice.name(of: "iPad16,3"), "iPad")
        XCTAssertEqual(ThisDevice.name(of: "iPhone18,2"), "iPhone")
        XCTAssertEqual(ThisDevice.name(of: ""), "iPhone")
        let isPad = UIDevice.current.userInterfaceIdiom == .pad
        XCTAssertEqual(ThisDevice.name, isPad ? "iPad" : "iPhone", "the one this runs on")
        XCTAssertEqual(NasbyClient.userAgent.hasSuffix(" (iPad)"), isPad, NasbyClient.userAgent)
        XCTAssertTrue(NasbyClient.userAgent.hasPrefix("Nasby-iOS/"))
    }

    /// The list of sign-ins tells the app on an iPad from the app on an iPhone, by what it said of itself.
    func testASignInFromAnIPadSaysSo() {
        XCTAssertEqual(Security.device("Nasby-iOS/0.3.0 (iPad)"), "Nasby on an iPad")
        XCTAssertEqual(Security.icon("Nasby-iOS/0.3.0 (iPad)"), "ipad")
        XCTAssertEqual(SignInsView.name(of: "Nasby-iOS/0.3.0 (iPad)"), "Nasby on an iPad")
        XCTAssertEqual(Security.device("Nasby-iOS/0.3.0"), "Nasby on an iPhone")
        XCTAssertEqual(Security.icon("Nasby-iOS/0.3.0"), "iphone")
    }
}
