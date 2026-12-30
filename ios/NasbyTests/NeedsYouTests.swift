import XCTest
@testable import Nasby

/// Home's "Needs you" card, who can open a shared link, and how Status says what isn't being looked after.
/// No server needed: the replies are made here.
@MainActor
final class NeedsYouTests: XCTestCase {
    private final class Told: URLProtocol {
        static let replies = Locked<[String: String]>([:])
        static let sent = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let what = "\(request.httpMethod ?? "GET") \(url.path)"
            Self.sent.value.append(what)
            let body = Self.replies.value[what]
            guard let http = HTTPURLResponse(url: url, statusCode: body == nil ? 404 : 200, httpVersion: "HTTP/1.1",
                                             headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data((body ?? #"{"detail": "Not Found"}"#).utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ replies: [String: String]) -> NasbyClient {
        Told.replies.value = replies
        Told.sent.value = []
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    func testTheRowsAndTheirOrder() {
        XCTAssertEqual(NeedsYou.rows(hold: true, leads: true, locked: 2), [.hold, .review, .locked])
        XCTAssertEqual(NeedsYou.rows(hold: false, leads: false, locked: 1), [.locked])
        XCTAssertEqual(NeedsYou.rows(hold: false, leads: false, locked: 0), [])
        XCTAssertEqual(NeedsYou.waiting(1), "1 file is waiting for your yes")
        XCTAssertEqual(NeedsYou.waiting(128), "128 files are waiting for your yes")
    }

    func testSubtitlesAndFilmDescriptionsArentNews() {
        func news(_ name: String, _ ext: String?, _ kind: String?) -> Bool { HomeView.isNews(Item(id: 1, path: name, name: name, ext: ext, kind: kind)) }
        XCTAssertTrue(news("a.mp4", ".mp4", "video"))
        XCTAssertFalse(news("a.xmp", ".xmp", "sidecar"))
        XCTAssertFalse(news("a.nfo", ".nfo", "other"))
        XCTAssertFalse(news("a.SRT", nil, nil))
        XCTAssertFalse(news("a.vtt", ".vtt", nil))
        XCTAssertFalse(news("a.sub", ".sub", nil))
    }

    func testTheSpaceBar() {
        func shares(_ photos: Int64, _ videos: Int64, _ music: Int64 = 0) -> [Insight.Analytics.Share] {
            [.init(label: "Photos", bytes: photos), .init(label: "Videos", bytes: videos), .init(label: "Music", bytes: music)]
        }
        func names(_ plan: SpaceBar.Plan) -> [String] {
            switch plan {
            case .meter: []
            case .disk(let pieces): ["disk"] + pieces.map(\.label)
            case .kinds(let pieces): ["kinds"] + pieces.map(\.label)
            }
        }
        let disk = DiskSpace(used: 1000, total: 2000)
        XCTAssertEqual(SpaceBar.plan([], disk: disk), .meter)
        XCTAssertEqual(SpaceBar.plan(shares(0, 0), disk: disk), .meter)
        XCTAssertEqual(names(SpaceBar.plan(shares(300, 600), disk: disk)), ["disk", "Photos", "Videos", "Not indexed", "Free"])
        // 1 % of what's used isn't worth a piece
        XCTAssertEqual(names(SpaceBar.plan(shares(390, 600), disk: disk)), ["disk", "Photos", "Videos", "Free"])
        XCTAssertEqual(names(SpaceBar.plan(shares(700, 600), disk: disk)), ["kinds", "Photos", "Videos"])
        XCTAssertEqual(names(SpaceBar.plan(shares(1, 2, 3), disk: nil)), ["kinds", "Photos", "Videos", "Music"])

        XCTAssertEqual(SpaceBar.widths([50, 50], of: 100, in: 102), [50, 50])
        // A tiny one still shows, and all of it stays on the bar
        let widths = SpaceBar.widths([1, 9999], of: 10000, in: 102)
        XCTAssertEqual(widths[0], 3, accuracy: 0.001)
        XCTAssertEqual(widths[1], 97, accuracy: 0.001)
    }

    func testWhoCanOpenALink() async throws {
        let client = nas(["GET /api/shares/address": #"{"url": "", "by": "", "reach": "private", "can_set": true, "check": null}"#,
                          "POST /api/shares/address/check": #"{"state": "links", "said": "It works.", "at": "2026-12-27T10:00:00.123456+00:00"}"#])
        let address = try await client.shareAddress()
        XCTAssertFalse(address.isPublic)
        XCTAssertTrue(address.canSet)
        let check = try await client.checkShareAddress()
        XCTAssertEqual(check.state, "links")
        XCTAssertNotNil(check.at)
        XCTAssertEqual(Told.sent.value, ["GET /api/shares/address", "POST /api/shares/address/check"])

        let me: Me? = nil
        XCTAssertTrue(FilesExtra.SharedLinkSheet.lead("this file", reach: address, me: me).hasPrefix("The link shows this file"))
        // An older Nasby has no such address, and the sheet says what it said before
        do {
            _ = try await nas([:]).shareAddress()
            XCTFail("An older Nasby has no such address")
        } catch {
            XCTAssertEqual(error as? APIError, .notFound("Not Found"))
        }
        XCTAssertTrue(FilesExtra.SharedLinkSheet.lead("this file", reach: nil, me: me).hasPrefix("Anyone with the link can see this file"))
    }

    func testDrivesNobodyChecksArentHealthy() throws {
        func drives(_ online: Bool, note: String = "") throws -> DriveHealth {
            try NasbyClient.decoder.decode(DriveHealth.self, from: Data(#"{"online": \#(online), "drives": [], "checked": "2026-11-03T04:00:00+00:00", "note": "\#(note)"}"#.utf8))
        }
        let stopped = try drives(false)
        XCTAssertEqual(StatusView.word(drives: stopped), .attention)
        XCTAssertTrue(StatusView.isUnchecked(stopped))
        XCTAssertTrue(StatusView.unchecked(stopped).contains("not since"))
        let off = try drives(false, note: "DRIVE_HEALTH=off")
        XCTAssertEqual(StatusView.word(drives: off), .off)
        XCTAssertFalse(StatusView.isUnchecked(off))
        XCTAssertEqual([StatusView.Word.good, .attention, .off].map(\.words), ["Good", "Needs attention", "Off"])
    }

    func testCleanUpIsCalledThat() {
        XCTAssertEqual(Page.cleanup.title, "Clean up")
    }
}
