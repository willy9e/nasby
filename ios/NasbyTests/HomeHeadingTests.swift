import SwiftUI
import XCTest
@testable import Nasby

/// Home's bar at the top: its buttons are one block, and the greeting stands right beside it, with the account's name and
/// whole on the narrowest iPhone.
@MainActor
final class HomeHeadingTests: XCTestCase {
    /// The most there is to say: a Wednesday afternoon in September.
    private let long = DateComponents(calendar: Calendar(identifier: .gregorian), year: 2026, month: 9, day: 30, hour: 14).date!

    /// Answers who's signed in, and nothing else.
    private final class Answers: URLProtocol {
        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}
        override func startLoading() {
            guard let url = request.url, let http = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(#"{"version": "0.27.0", "me": {"name": "Owner", "role": "owner", "owner": true}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []}"#.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    /// Where the buttons and the greeting are in a bar this wide. Nil when the bar has left the greeting out.
    private func bar(_ wide: CGFloat, name: String?) async throws -> (block: CGRect, greeting: CGRect?) {
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Answers.self]
        let session = Session(signedInTo: NasbyClient(base: URL(string: "http://home.test:8484")!, token: "abc", session: URLSession(configuration: setup)),
                              defaults: try XCTUnwrap(UserDefaults(suiteName: "home-bar-tests")))
        await session.refreshConfig()
        XCTAssertTrue(session.placeToAdd("Inbox") != nil, "the block has its three buttons")
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        var block = CGRect.zero, greeting: CGRect?
        let page = NavigationStack {
            Color.clear
                .navigationTitle("Home").navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        HomeBlock(adding: .constant(nil)).onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { block = $0 }
                    }
                    ToolbarItem(placement: .principal) {
                        HomeHeading(greets: true, name: name, address: "", now: long)
                            .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { greeting = $0 }
                    }
                }
        }
        .environment(session)
        .environment(\.horizontalSizeClass, .compact)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: wide, height: 800)
        window.rootViewController = UIHostingController(rootView: page.barsAcross())
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        for _ in 0..<40 where greeting == nil { try await Task.sleep(for: .milliseconds(50)) }
        try await Task.sleep(for: .milliseconds(300))
        // What the bar leaves out is out of the window: its place is before the screen then
        if let there = greeting, there.minX <= 0 { greeting = nil }
        return (block, greeting)
    }

    private func width(_ text: String, _ style: UIFont.TextStyle) -> CGFloat {
        (text as NSString).size(withAttributes: [.font: UIFont.preferredFont(forTextStyle: style, compatibleWith: UITraitCollection(preferredContentSizeCategory: .large))]).width
    }

    func testTheGreetingStandsRightBesideTheButtonsAndIsWhole() async throws {
        // iOS 27.2 squeezes what stands in the middle of the bar to some 60 points here. The bar is measured where it has been seen whole.
        if #unavailable(iOS 27.3) { throw XCTSkip("the bar of this iOS gives the greeting no room") }
        for wide in [375, 402, 440] as [CGFloat] {
            for name in [nil, "Alexandra"] {
                let (block, there) = try await bar(wide, name: name)
                let greeting = try XCTUnwrap(there, "\(wide): the greeting is in the bar")
                XCTAssertEqual(block.width, 132, accuracy: 8, "three buttons, close together")
                XCTAssertGreaterThan(greeting.minX, block.maxX, "\(wide)")
                XCTAssertLessThan(greeting.minX, block.maxX + 28, "\(wide): right beside them")
                XCTAssertLessThanOrEqual(greeting.height, 44, "\(wide): no higher than the buttons")
                // The squid, and the longest greeting over the day or over the name
                let needs = 41 + (name.map { max(width("Good afternoon", .caption1), width($0, .headline)) } ?? width("Good afternoon", .headline))
                XCTAssertGreaterThanOrEqual(greeting.width, needs, "\(wide), \(name ?? "no name")")
            }
        }
    }

    /// The clock and the camera of a folded iPhone Duo leave its bar 266 points. The bar shows no greeting at all when it
    /// asks for more than is left beside the buttons.
    func testThereIsAPlaceForItBesideTheClockOfAFoldedDuo() async throws {
        // iOS 27.2 squeezes what stands in the middle of the bar to some 60 points here. The bar is measured where it has been seen whole.
        if #unavailable(iOS 27.3) { throw XCTSkip("the bar of this iOS gives the greeting no room") }
        for name in [nil, "Alexandra", "Maximiliane-Charlotte"] {
            let (block, there) = try await bar(282, name: name)
            let greeting = try XCTUnwrap(there, "\(name ?? "no name"): the greeting is in the bar")
            XCTAssertGreaterThan(greeting.minX, block.maxX)
            XCTAssertGreaterThanOrEqual(greeting.width, width("Good afternoon", .caption1) * 0.9)
        }
    }

    func testWhoIsGreeted() throws {
        func me(_ json: String) throws -> Me { try NasbyClient.decode(Data(json.utf8)) }
        // A NAS from before the Accounts page knows its owner only as "Owner"
        XCTAssertNil(try me(#"{"name": "Owner", "role": "owner", "owner": true}"#).firstName)
        XCTAssertNil(try me(#"{"name": "Owner", "role": "owner", "owner": true, "needs_profile": true}"#).firstName, "nobody has said yet who they are")
        XCTAssertEqual(try me(#"{"name": "Alexandra Berg", "role": "owner", "owner": true, "needs_profile": false}"#).firstName, "Alexandra")
        XCTAssertEqual(try me(#"{"name": "Kim Lee", "role": "editor", "owner": false}"#).firstName, "Kim")
        XCTAssertNil(try me(#"{"name": "  ", "role": "viewer", "owner": false}"#).firstName)
    }
}
