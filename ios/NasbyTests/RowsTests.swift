import SwiftUI
import XCTest
@testable import Nasby

/// Rows on one card, beside each other where a page is wide enough: the card is as high as they are, from the start.
/// No server needed.
@MainActor
final class RowsTests: XCTestCase {
    /// What the NAS has sent so far, and where it has come to stand on the page.
    @Observable final class Come {
        var rows = 0
        var isShort = false
        var hasMore = false
        @ObservationIgnored var frames: [Int: CGRect] = [:]
        @ObservationIgnored var card = CGRect.zero
        @ObservationIgnored var foot = CGRect.zero
    }

    private struct Page: View {
        struct One: Identifiable { var id: Int }
        var come: Come

        var body: some View {
            if come.rows == 0 { ProgressView() } else {
                Upkeep.Scroll {
                    Upkeep.Rows(items: (0..<come.rows).map(One.init), least: 310, isShort: come.isShort, more: come.hasMore ? AnyView(more) : nil) { one in
                        GlanceRow(icon: "doc.text", title: "File \(one.id)", detail: one.id % 3 == 1 ? "Short" : "What there is to say of it takes one line across the page, and two in half of it") {
                            if one.id == 0 { Chip(text: "the first") }
                        }
                        .cardRow(tight: true)
                        .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { come.frames[one.id] = $0 }
                    }
                    .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { come.card = $0 }
                }
            }
        }

        private var more: some View {
            Text("More").frame(maxWidth: .infinity, minHeight: 44).onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { come.foot = $0 }
        }
    }

    private func window(_ width: CGFloat, _ page: some View) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: width, height: 669)
        window.rootViewController = UIHostingController(rootView: page)
        window.makeKeyAndVisible()
        return window
    }

    /// Waits until it's there, and stays as it is.
    private func rest<Place: Equatable>(_ place: () -> Place?) async throws {
        var last: Place?, same = 0
        for _ in 0..<60 where same < 4 {
            try await Task.sleep(for: .milliseconds(100))
            let now = place()
            same = now != nil && now == last ? same + 1 : 0
            last = now
        }
    }

    /// Opens a page with as many rows, which are there at once or come from the NAS, and looks at how high they are and their card is.
    private func open(_ width: CGFloat, _ count: Int, isShort: Bool = false, hasMore: Bool = false, isLater: Bool, line: UInt = #line) async throws {
        let come = Come()
        (come.isShort, come.hasMore, come.rows) = (isShort, hasMore, isLater ? 0 : count)
        let window = try window(width, Page(come: come))
        defer { window.isHidden = true; window.rootViewController = nil }
        if isLater {
            try await Task.sleep(for: .milliseconds(300))
            come.rows = count
        }
        try await rest { come.frames.count == count ? come.frames.values.sorted { ($0.minY, $0.minX) < ($1.minY, $1.minX) } + [come.card] : nil }
        let lines = Dictionary(grouping: come.frames.values) { $0.minY.rounded() }, what = "\(count) rows, \(width) wide, isLater \(isLater), hasMore \(hasMore)"
        XCTAssertEqual(come.frames.count, count, what, line: line)
        XCTAssertLessThan(lines.count, count, "\(what): some stand beside each other", line: line)
        XCTAssertEqual(come.card.height, lines.values.map { $0.map(\.height).max() ?? 0 }.reduce(0, +) + come.foot.height, accuracy: 2, what, line: line)
    }

    /// For a page with a list that's never long (`isShort`), all of whose rows are measured.
    func testAShortListIsAsHighAsItsRows() async throws {
        for (width, count) in [(951, 3), (951, 5), (843, 3)] as [(CGFloat, Int)] {
            for isLater in [true, false] { try await open(width, count, isShort: true, isLater: isLater) }
        }
    }

    /// Any list, also one that can be long and makes its rows as they scroll into view. Across the whole page each row took a line less than
    /// beside another, and the card stayed as high as that until the iPhone was turned: the last row was cut off.
    func testNoListCutsOffItsLastRow() async throws {
        for (width, count) in [(951, 3), (951, 5), (951, 9), (843, 3)] as [(CGFloat, Int)] {
            for isLater in [true, false] { try await open(width, count, isLater: isLater) }
        }
        for isLater in [true, false] { try await open(951, 5, hasMore: true, isLater: isLater) }
    }

    private func scroll(in view: UIView) -> UIScrollView? {
        if let one = view as? UIScrollView, one.bounds.height > 200 { return one }
        return view.subviews.lazy.compactMap { self.scroll(in: $0) }.first
    }

    /// How high a long one is iOS can only guess at first. Once it has been scrolled to its end it knows.
    func testALongListEndsWithItsLastRow() async throws {
        let come = Come(), count = 80
        come.rows = count
        let window = try window(951, Page(come: come))
        defer { window.isHidden = true; window.rootViewController = nil }
        try await rest { come.frames.isEmpty ? nil : come.card }
        XCTAssertLessThan(come.frames.count, count, "its rows are made as they scroll into view")
        let page = try XCTUnwrap(scroll(in: window))
        func end() -> CGFloat { page.contentSize.height + page.adjustedContentInset.bottom - page.bounds.height }
        for _ in 0..<40 where come.frames[count - 1] == nil || abs(page.contentOffset.y - end()) > 1 {
            page.setContentOffset(CGPoint(x: 0, y: end()), animated: false)
            try await Task.sleep(for: .milliseconds(100))
        }
        try await rest { [come.card, come.frames[count - 1] ?? .zero] }
        let last = try [count - 2, count - 1].map { try XCTUnwrap(come.frames[$0]) }
        XCTAssertEqual(last[0].minY, last[1].minY, accuracy: 1, "they stand beside each other")
        XCTAssertEqual(come.card.maxY, last.map(\.maxY).max() ?? 0, accuracy: 2)
        XCTAssertLessThan(come.card.maxY, window.bounds.maxY, "all of it can be seen")
    }

    /// Search's card with the saved searches, which come from the NAS.
    private struct SavedPage: View {
        var come: Come
        @State private var said: Said?
        @State private var problem: String?

        var body: some View {
            NavigationStack {
                Upkeep.Scroll {
                    Text("Above")
                    if come.rows > 0 {
                        SavedSearchesCard(saved: (0..<come.rows).map {
                            SavedSearch(id: $0, name: $0 % 3 == 1 ? "Short" : "Everything that says anything about the house, and what was paid for it in these years", params: ["q": "house"])
                        }, said: $said, problem: $problem) {}
                            .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { come.card = $0 }
                    }
                    Text("Below")
                }
            }
        }
    }

    /// Folding and opening the iPhone has it measured anew, so the card is as high as it should be after that. It's as high from the start.
    func testSavedSearchesAreAllInSight() async throws {
        let session = Session(signedInTo: NasbyClient(base: URL(string: "http://nas:8484")!, token: "abc"))
        for (width, count) in [(700, 3), (843, 4), (951, 5)] as [(CGFloat, Int)] {
            for isLater in [true, false] {
                let come = Come()
                come.rows = isLater ? 0 : count
                let window = try window(width, SavedPage(come: come).environment(session).environment(TabRowState()))
                defer { window.isHidden = true; window.rootViewController = nil }
                try await Task.sleep(for: .milliseconds(300))
                come.rows = count
                var high: [CGFloat] = []
                for width in [width, 466, width] {
                    window.frame.size.width = width
                    try await rest { come.card == .zero ? nil : come.card }
                    high.append(come.card.height)
                }
                XCTAssertEqual(high[0], high[2], accuracy: 1, "\(count), \(width) wide, isLater \(isLater)")
            }
        }
    }

    /// A NAS on which three files were filed. Their names take a line more in half of the page.
    private final class Decided: URLProtocol {
        static let rows = ["What was paid for the house in the spring of this year, and more", "Short", "What was paid for the house in the fall of this year, and more"]
            .enumerated().map { #"{"id": \#($0.offset + 1), "from_path": "Inbox/\#($0.element).pdf", "to_path": "Bills/Utilities/\#($0.element).pdf", "status": "approved", "can_undo": true}"# }
        static let known = [
            "/api/health": #"{"ok": true, "version": "0.24.0"}"#,
            "/api/config": #"{"version": "0.24.0", "me": {"owner": true, "name": "Owner", "role": "owner"}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []}"#,
            "/api/suggestions/history": #"{"total": 3, "counts": {"approved": 3}, "rows": [\#(rows.joined(separator: ","))]}"#,
        ]

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url, let http = HTTPURLResponse(url: url, statusCode: Self.known[url.path] == nil ? 404 : 200, httpVersion: "HTTP/1.1",
                                                                    headerFields: ["Content-Type": "application/json"]) else { return }
            // The rows come once the page has opened: until then it's measured again and again by itself
            Thread.sleep(forTimeInterval: url.path == "/api/config" ? 0 : 0.7)
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data((Self.known[url.path] ?? "").utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    /// A page as it is: what was decided in Review. "Undo move" on its last row was cut off, with the folder the file went to.
    func testReviewsHistoryIsAllInSight() async throws {
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Decided.self]
        let session = Session(signedInTo: NasbyClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup)))
        for width in [951, 874] as [CGFloat] {
            let window = try window(width, TabPages(router: Router()) { ReviewHistoryView() }.environment(TabRowState()).environment(session))
            defer { window.isHidden = true; window.rootViewController = nil }
            var high: [CGFloat] = []
            for width in [width, 466, width] {
                window.frame.size.width = width
                try await rest { self.scroll(in: window)?.contentSize.height }
                high.append(scroll(in: window)?.contentSize.height ?? 0)
            }
            XCTAssertGreaterThan(high[1], high[2] + 40, "it's the list, and folded each row has a line of its own")
            XCTAssertGreaterThan(high[0], high[2] - 2, "opened \(width) wide it's as high as after it was folded and opened")
        }
    }
}
