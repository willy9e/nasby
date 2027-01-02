import XCTest
@testable import Nasby

/// Analytics' Network card: what the NAS says went over the network, and that a NAS which can't say gets no card.
/// No server needed: the replies are made here.
@MainActor
final class NetworkTests: XCTestCase {
    private final class Told: URLProtocol {
        nonisolated(unsafe) static var status = 200
        nonisolated(unsafe) static var says = ""
        nonisolated(unsafe) static var asked: [URLRequest] = []

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            Self.asked.append(request)
            guard let http = HTTPURLResponse(url: url, statusCode: Self.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(Self.says.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ status: Int, _ says: String) -> NasbyClient {
        (Told.status, Told.says, Told.asked) = (status, says, [])
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://network.test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private let week = """
    {"range": "week", "since": "2027-01-01", "sent": 5000, "received": 300,
     "reasons": [{"key": "stream", "label": "Streaming", "sent": 4000, "received": 100},
                 {"key": "download", "label": "Downloads", "sent": 1000, "received": 0},
                 {"key": "upload", "label": "Uploads", "sent": 0, "received": 200},
                 {"key": "share", "label": "Shared links", "sent": 0, "received": 0},
                 {"key": "picture", "label": "Pictures and previews", "sent": 0, "received": 0},
                 {"key": "page", "label": "Pages and lists", "sent": 0, "received": 0},
                 {"key": "cloud", "label": "Cloud drives", "sent": 0, "received": 0}],
     "places": {"home": 5200, "outside": 100},
     "points": [{"t": "2027-01-01T00:00:00+01:00", "by": {"stream": 4100, "download": 1000}},
                {"t": "2027-01-02T00:00:00+01:00", "by": {"upload": 200}}]}
    """

    func testTheRangeIsReadAsTheNASSendsIt() async throws {
        let client = nas(200, week)
        let asked = try await client.network(range: .week)
        let network = try XCTUnwrap(asked)
        XCTAssertEqual(Told.asked.map(\.url?.absoluteString), ["http://network.test:8484/api/analytics/network?range=week"])
        XCTAssertEqual(network.since, "2027-01-01")
        XCTAssertEqual([network.sent.whole, network.received.whole], [5000, 300])
        XCTAssertEqual(network.reasons.map(\.key), ["stream", "download", "upload", "share", "picture", "page", "cloud"])
        XCTAssertEqual([network.places.home.whole, network.places.outside.whole], [5200, 100])
        XCTAssertEqual(network.points.first?.by["stream"]?.whole, 4100)
        // Only what has something in the range is drawn and named
        XCTAssertEqual(network.drawn.map(\.label), ["Streaming", "Downloads", "Uploads"])
        XCTAssertEqual(network.drawn.map(\.total), [4100, 1000, 200])
        XCTAssertEqual(network.points.map(\.total), [5100, 200])
    }

    func testANewNASWithNothingCountedHasNoSince() async throws {
        let client = nas(200, #"{"range": "day", "since": null, "sent": 0, "received": 0, "reasons": [], "places": {"home": 0, "outside": 0}, "points": []}"#)
        let asked = try await client.network(range: .day)
        let network = try XCTUnwrap(asked)
        XCTAssertNil(network.since)
        XCTAssertEqual(Insight.Network.foot(since: network.since), "Builds up from now: Nasby started counting today.")
        XCTAssertTrue(network.drawn.isEmpty)
    }

    func testTheFootSaysSinceWhenAndWhatIsLeftOut() {
        let day = DueChip.date(Dates.parse("2027-01-01")!)
        XCTAssertEqual(Insight.Network.foot(since: "2027-01-01"),
                       "Counts what Nasby itself sends and receives since \(day). Updates, and a connected AI or email service, aren't counted.")
    }

    func testTheSpeedIsReadAndSaid() async throws {
        let client = nas(200, #"{"sent_per_s": 40265318, "received_per_s": 1258291, "reasons": ["stream", "page"]}"#)
        let now = try await client.networkNow()
        XCTAssertEqual(Told.asked.map(\.url?.path), ["/api/analytics/network/now"])
        XCTAssertEqual([now.sentPerS.whole, now.receivedPerS.whole], [40_265_318, 1_258_291])
        XCTAssertEqual(now.reasons, ["stream", "page"])
        XCTAssertEqual(now.reason, "Streaming")
        XCTAssertFalse(now.isQuiet)
        let quiet = try NasbyClient.decoder.decode(Insight.NetworkNow.self, from: Data(#"{"sent_per_s": 0, "received_per_s": 0, "reasons": []}"#.utf8))
        XCTAssertTrue(quiet.isQuiet)
        XCTAssertNil(quiet.reason)
    }

    /// An older NAS has no such address: 404, and for an account that isn't the owner's, 403. No card, and no error.
    func testAnOlderNASHasNoCard() async throws {
        for (status, says) in [(404, #"{"detail": "Not Found"}"#), (403, #"{"detail": "Your account can't do that."}"#)] {
            let asked = try await nas(status, says).network(range: .week)
            XCTAssertNil(asked, "\(status)")
        }
    }

    /// Anything else that goes wrong is said on the card.
    func testAFailureIsNotTakenForAnOlderNAS() async {
        do {
            _ = try await nas(500, #"{"detail": "Nasby had a problem."}"#).network(range: .week)
            XCTFail("no error")
        } catch {}
    }

    /// A point's time is shown as the NAS's clock had it, wherever this is read.
    func testAPointIsNamedByTheNASsClock() {
        let at = "2027-01-01T14:00:00+01:00"
        XCTAssertEqual(Insight.Network.name(at, .day, locale: Locale(identifier: "en_GB")), "14")
        XCTAssertEqual(Insight.Network.name(at, .month, locale: Locale(identifier: "en_US")), "Jan 1")
        XCTAssertEqual(Insight.Network.name(at, .year, locale: Locale(identifier: "en_US")), "Jan")
    }

    func testTheCardCanBeHiddenUnderTheWebsName() {
        // After the numbers, where the web has it
        XCTAssertEqual(Insight.AnalyticsPart.allCases.firstIndex(of: .network), Insight.AnalyticsPart.allCases.firstIndex(of: .tiles).map { $0 + 1 })
        XCTAssertEqual(Insight.AnalyticsPart.network.rawValue, "network")
        XCTAssertEqual(Insight.AnalyticsPart.network.title, "Network")
    }
}
