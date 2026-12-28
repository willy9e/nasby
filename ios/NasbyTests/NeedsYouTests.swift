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
