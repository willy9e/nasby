import XCTest
@testable import Nasby

/// Pictures and Home: how many drawings of documents are asked for at once, and what a sign-out lets go of.
/// No server needed: the replies are made here.
@MainActor
final class TuneT2Tests: XCTestCase {
    /// Answers for the NAS. A picture is only answered when the test lets it go.
    private final class Desk: @unchecked Sendable {
        private let lock = NSLock()
        private var version = ""
        private var held: [Told] = []
        func begin(_ version: String) { lock.withLock { (self.version, held) = (version, []) } }
        var said: String { lock.withLock { version } }
        func hold(_ one: Told) { lock.withLock { held.append(one) } }
        var holding: Int { lock.withLock { held.count } }
        func letGo() {
            let all = lock.withLock {
                defer { held = [] }
                return held
            }
            for one in all { one.answer(404, "{}") }
        }
    }

    private final class Told: URLProtocol {
        static let desk = Desk()
        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            let path = request.url?.path ?? ""
            switch path {
            case "/api/health": answer(200, #"{"ok": true, "version": "\#(Self.desk.said)"}"#)
            case "/api/config":
                answer(200, #"{"version": "\#(Self.desk.said)", "me": {"name": "Ann", "owner": true, "role": "owner"}, "immich": false, "inbox": "Scans", "categories": [], "thumb_exts": []}"#)
            case _ where path.hasPrefix("/api/thumb/"): Self.desk.hold(self)
            default: answer(404, "{}")
            }
        }

        func answer(_ status: Int, _ body: String) {
            guard let url = request.url, let http = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas() -> NasbyClient {
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://tune.test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    /// Of `count` document pictures asked for together, how many are on their way to a NAS of that version.
    private func underWay(_ count: Int, of version: String) async throws -> Int {
        Told.desk.begin(version)
        let client = nas(), session = Session(signedInTo: client)
        await session.refreshConfig()
        XCTAssertEqual(session.config?.version, version)
        let asked = (0..<count).map { id in
            Task { _ = await Pictures.shared.image(client.thumbURL(id), from: client, oneAtATime: true) }
        }
        try await Task.sleep(for: .milliseconds(500))
        let held = Told.desk.holding
        let answering = Task {
            while !Task.isCancelled {
                Told.desk.letGo()
                try? await Task.sleep(for: .milliseconds(10))
            }
        }
        for one in asked { await one.value }
        answering.cancel()
        return held
    }

    func testDocumentPicturesComeSideBySideWhereTheNASCanDrawThem() async throws {
        let new = try await underWay(2, of: "0.40.0")
        XCTAssertEqual(new, 2)
        // Before 0.23.9 two at once could stop the NAS's web page
        let old = try await underWay(2, of: "0.23.8")
        XCTAssertEqual(old, 1)
    }

    /// Over https one line can carry a hundred requests, so the app keeps count itself.
    func testALongListDoesntAskForThemAllAtOnce() async throws {
        let held = try await underWay(30, of: "0.40.0")
        XCTAssertEqual(held, 6)
    }

    /// The next to sign in may get a client at the same place in memory, which these are known by.
    func testASignOutForgetsTheUnpackings() throws {
        let client = nas(), session = Session(signedInTo: client)
        let job = try NasbyClient.decoder.decode(UnpackJob.self, from: Data(#"{"id": "j1", "item_id": 7, "name": "Trip.zip", "state": "done", "written": 1, "total": 1, "files": 1, "path": "Docs/Trip", "is_folder": true, "left_out": 0, "error": null, "password": false}"#.utf8))
        Archives.Jobs.shared.track(job, paths: nil, item: 7, client: client, session: session)
        XCTAssertNotNil(Archives.Jobs.shared.of(7, client))
        session.ended(for: client)
        XCTAssertNil(Archives.Jobs.shared.of(7, client))
    }

    func testEmptyingThePicturesEmptiesThePinsToo() throws {
        XCTAssertEqual(PinPictures.shared.kept.totalCostLimit, 40 << 20)
        let url = try XCTUnwrap(URL(string: "http://tune.test:8484/api/thumb/1"))
        PinPictures.shared.kept.setObject(UIImage(), forKey: url as NSURL)
        Pictures.shared.clear()
        XCTAssertNil(PinPictures.shared.ready(url))
    }

    /// Home asks for the counts and no longer for all of Analytics: the bars are to be the same.
    func testTheCountsMakeTheSameBarsAsAnalytics() throws {
        let rows = [("image", 300), ("video", 900), ("pdf", 4), ("ebook", 8), ("archive", 100), (nil, 5)] as [(String?, Int)]
        func json(_ count: String) -> String {
            rows.map { #"{"kind": \#($0.0.map { "\"\($0)\"" } ?? "null"), "\#(count)": 1, "bytes": \#($0.1)}"# }.joined(separator: ",")
        }
        let analytics = try NasbyClient.decoder.decode(Insight.Analytics.self, from: Data(#"{"index": {"kinds": [\#(json("files"))]}}"#.utf8))
        let stats = try NasbyClient.decoder.decode(Stats.self, from: Data(#"{"totals": {"n": 6, "bytes": 1317}, "kinds": [\#(json("n"))], "pending": 0, "errors": []}"#.utf8))
        XCTAssertEqual(stats.shares, analytics.shares)
        XCTAssertEqual(stats.shares.map(\.bytes), [300, 900, 0, 12, 105])
    }
}
