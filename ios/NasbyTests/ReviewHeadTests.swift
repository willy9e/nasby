import SwiftUI
import XCTest
@testable import Nasby

/// What stands over Review's list: where each part is, and that they stay the same views as an iPhone is turned.
@MainActor
final class ReviewHeadTests: XCTestCase {
    @MainActor @Observable final class Shown {
        var isTight = true
        /// How wide "Approve all 10" is, with "12 match these filters" beside it or without.
        var all: CGFloat = 96
        var typed = ""
        var isAsking = false
        var frames: [String: CGRect] = [:]
    }

    private struct Page: View {
        @Bindable var shown: Shown

        var body: some View {
            ScrollView {
                Filing.Head(isTight: shown.isTight, gap: 10) {
                    part("number", Color.red.frame(width: 170, height: 26)).headPart(.number)
                    part("chips", Color.blue.frame(width: 218, height: 32)).headPart(.chips)
                    part("fields", TextField("Name contains…", text: $shown.typed).frame(maxWidth: .infinity, minHeight: 44)).headPart(.fields)
                    part("all", Color.green.frame(width: shown.all, height: 34))
                        .confirmationDialog("Approve all 10?", isPresented: $shown.isAsking, titleVisibility: .visible) { Button("Approve 10") {} }
                        .headPart(.all)
                }
                .coordinateSpace(.named("head"))
            }
        }

        private func part(_ name: String, _ view: some View) -> some View {
            view.onGeometryChange(for: CGRect.self) { $0.frame(in: .named("head")) } action: { shown.frames[name] = $0 }
        }
    }

    private func open(_ shown: Shown, width: CGFloat, _ look: @MainActor (UIWindow) async throws -> Void) async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), host = UIHostingController(rootView: Page(shown: shown))
        host.safeAreaRegions = []
        window.frame = CGRect(x: 0, y: 0, width: width, height: 640)
        window.rootViewController = host
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        try await until { shown.frames.count == 4 }
        try await look(window)
    }

    private func until(_ holds: @MainActor () -> Bool) async throws { for _ in 0..<60 where !holds() { try await Task.sleep(for: .milliseconds(100)) } }

    /// Chips are given just the width they asked for. Two that are thirds of a point wide add up to a hair more in another order,
    /// and the second went to a line there was no room for.
    func testChipsStayInTheLineTheyAskedFor() async throws {
        let shown = Shown(), scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        func chip(_ name: String, _ width: CGFloat) -> some View {
            Color.blue.frame(width: width, height: 32).onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { shown.frames[name] = $0 }
        }
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 466, height: 640)
        window.rootViewController = UIHostingController(rootView: Filing.Head(isTight: true, gap: 10) {
            Flow { chip("one", 362 / 3); chip("two", 242 / 3) }.headPart(.chips)
        })
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        try await until { shown.frames.count == 2 }
        XCTAssertEqual(shown.frames["one"]?.minY, shown.frames["two"]?.minY)
    }

    /// A NAS with 4,200 suggestions, 1,200 of them for files with a word in their name. It can take its time over those.
    private final class Slow: URLProtocol {
        static let waits = Locked(true)
        /// How often they were looked for.
        static let looked = Locked(0)

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let isKept = url.query()?.contains("bill") == true, n = isKept ? 1200 : 4200
            if isKept { Self.looked.value += 1 }
            let reply = switch url.path {
            case "/api/health": #"{"ok": true, "version": "0.40.0"}"#
            case "/api/config": #"{"version": "0.40.0", "me": {"name": "Owner", "role": "owner", "owner": true}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []}"#
            case "/api/suggestions/groups": #"{"total": 4200, "matching": \#(n), "groups": [{"key": "Bills", "n": \#(n), "avg_conf": 0.9, "examples": []}]}"#
            case "/api/suggestions": #"[{"id": 1, "item_id": 1, "from_path": "Inbox/bill.pdf", "to_path": "Bills/bill.pdf", "confidence": 0.9, "status": "pending"}]"#
            default: "[]"
            }
            nonisolated(unsafe) let me = self
            func answer() {
                guard !isKept || !Self.waits.value else { return DispatchQueue.global().asyncAfter(deadline: .now() + 0.05) { answer() } }
                me.client?.urlProtocol(me, didReceive: HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!,
                                       cacheStoragePolicy: .notAllowed)
                me.client?.urlProtocol(me, didLoad: Data(reply.utf8))
                me.client?.urlProtocolDidFinishLoading(me)
            }
            answer()
        }
    }

    /// The page itself: with a word in a field, both go to their place at once, and are still there when what was looked for has come.
    func testTheFieldsDontHopWhileOthersAreLookedFor() async throws {
        (Slow.waits.value, Slow.looked.value) = (true, 0)
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Slow.self]
        let session = Session(signedInTo: NasbyClient(base: URL(string: "http://review.test:8484")!, token: "abc", session: URLSession(configuration: setup)),
                              defaults: try XCTUnwrap(UserDefaults(suiteName: "review-head-tests")))
        await session.refreshConfig()
        XCTAssertTrue(session.mayEverywhere(.organize), "there's a yes to all of them beside the fields")
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first), window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 951, height: 669)
        window.rootViewController = UIHostingController(rootView: NavigationStack { ReviewScreen() }.environment(session).barsAcross())
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func fields(_ view: UIView) -> [UITextField] { (view as? UITextField).map { [$0] } ?? view.subviews.flatMap(fields) }
        func places() -> [CGRect] { fields(window).map { $0.convert($0.bounds, to: window) }.sorted { $0.minX < $1.minX } }
        try await until { fields(window).count == 2 }
        try await Task.sleep(for: .milliseconds(500))
        let words = try XCTUnwrap(fields(window).max { $0.convert($0.bounds, to: window).minX < $1.convert($1.bounds, to: window).minX })
        words.becomeFirstResponder()
        // The field has to have heard that it's being typed in, or leaving it says nothing: an iPad takes a moment
        try await Task.sleep(for: .milliseconds(500))
        words.insertText("bill")
        try await Task.sleep(for: .milliseconds(200))
        words.resignFirstResponder()
        try await until { Slow.looked.value > 0 }
        try await Task.sleep(for: .milliseconds(500))
        let waiting = places()
        Slow.waits.value = false
        try await Task.sleep(for: .milliseconds(1200))
        XCTAssertGreaterThan(Slow.looked.value, 0)
        XCTAssertEqual(places(), waiting)
        XCTAssertEqual(places().count, 2)
    }

    /// All in one line on the open iPhone, until the fields would have no room in it for what's typed.
    func testTheFieldsKeepRoomForWhatsTyped() async throws {
        let shown = Shown()
        try await open(shown, width: 923) { _ in
            try await until { shown.frames["fields"]?.minX ?? 0 > 0 }
            XCTAssertEqual(shown.frames["fields"], CGRect(x: 510, y: 0, width: 413, height: 44))
            XCTAssertEqual(["number", "chips", "all"].map { shown.frames[$0]?.midY }, [22, 22, 22], "on one middle line")
            XCTAssertEqual(["number", "chips", "all"].map { shown.frames[$0]?.minX }, [0, 178, 404])
            shown.all = 262
            try await until { shown.frames["fields"]?.minX == 0 }
            XCTAssertEqual(shown.frames["fields"], CGRect(x: 0, y: 42, width: 560, height: 44), "247 aren't enough for two fields")
        }
    }

    /// Folded there are two lines of them, or three when a filter's own words take one, and on an ordinary iPhone held upright each has its own.
    func testEachStandsWhereTheresRoom() async throws {
        let shown = Shown()
        try await open(shown, width: 442) { _ in
            XCTAssertEqual(shown.frames["all"]?.origin, CGPoint(x: 0, y: 45), "in a second line")
            XCTAssertEqual(shown.frames["fields"], CGRect(x: 106, y: 40, width: 336, height: 44), "at its end")
            shown.all = 262
            try await until { shown.frames["fields"]?.minX == 0 }
            XCTAssertEqual(shown.frames["fields"], CGRect(x: 0, y: 82, width: 442, height: 44), "there's no room for them in it now")
            shown.isTight = false
            try await until { shown.frames["all"]?.minY ?? 0 > 100 }
            XCTAssertEqual(["number", "chips", "fields", "all"].map { shown.frames[$0]?.minY }, [0, 40, 84, 138], "what the filters leave comes after them")
        }
    }

    /// Folded and on its side there's room at the end of the second line, also beside what a filter leaves.
    func testOnItsSideTheyTakeTwoLines() async throws {
        let shown = Shown()
        shown.all = 262
        try await open(shown, width: 654) { _ in
            XCTAssertEqual(shown.frames["all"]?.origin, CGPoint(x: 0, y: 45))
            XCTAssertEqual(shown.frames["fields"], CGRect(x: 272, y: 40, width: 382, height: 44))
        }
    }

    /// The keyboard stays as an iPhone is turned, and so does the question about all of it.
    func testTurningAnIPhoneEndsNothing() async throws {
        func field(_ view: UIView) -> UITextField? { view as? UITextField ?? view.subviews.lazy.compactMap(field).first }
        let shown = Shown()
        shown.isTight = false
        try await open(shown, width: 402) { window in
            @MainActor func turn(_ isTight: Bool) async throws {
                window.frame.size.width = isTight ? 874 : 402
                shown.isTight = isTight
                try await Task.sleep(for: .milliseconds(700))
            }
            try await until { field(window) != nil }
            let first = try XCTUnwrap(field(window))
            XCTAssertTrue(first.becomeFirstResponder())
            for isTight in [true, false] {
                try await turn(isTight)
                XCTAssertTrue(field(window) === first && first.isFirstResponder, isTight ? "on its side" : "upright")
            }
            first.resignFirstResponder()
            shown.isAsking = true
            try await until { window.rootViewController?.presentedViewController != nil }
            let question = try XCTUnwrap(window.rootViewController?.presentedViewController)
            for isTight in [true, false] {
                try await turn(isTight)
                XCTAssertTrue(window.rootViewController?.presentedViewController === question, isTight ? "on its side" : "upright")
            }
        }
    }
}
