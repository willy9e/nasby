import XCTest
@testable import Nasby

/// Photos filtered by stars, place, camera and lens: what's asked of the NAS, what's offered to choose, and what
/// a NAS that can't yet, or Immich, is never asked. No server needed: the replies are made here.
final class FilterTests: XCTestCase {
    private final class Told: URLProtocol {
        static let answer = Locked<@Sendable (URLRequest, String) -> (status: Int, body: String)>({ _, _ in (404, "") })
        static let asked = Locked<[String]>([])
        static let sent = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let body = Self.body(of: request) ?? ""
            if url.path != "/api/health", url.path != "/api/config" {
                Self.asked.value.append([url.path, url.query].compactMap { $0 }.joined(separator: "?"))
                if !body.isEmpty { Self.sent.value.append(body) }
            }
            let reply = url.path == "/api/health" ? (200, #"{"ok": true, "version": "0.52.0"}"#) : Self.answer.value(request, body)
            guard let http = HTTPURLResponse(url: url, statusCode: reply.0, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.1.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        private static func body(of request: URLRequest) -> String? {
            guard let stream = request.httpBodyStream else { return request.httpBody.map { String(decoding: $0, as: UTF8.self) } }
            stream.open()
            defer { stream.close() }
            var all = Data(), some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { all.append(contentsOf: some[..<n]) }
            return String(decoding: all, as: UTF8.self)
        }
    }

    private func nas(_ body: String) -> NasbyClient {
        Told.answer.value = { _, _ in (200, body) }
        Told.asked.value = []
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func config(_ extra: String) throws -> ServerConfig {
        let body = #"{"version": "0.52.0", "me": {"name": "Ana", "role": "viewer", "owner": false, "folders": [], "rights": []}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []\#(extra)}"#
        return try NasbyClient.decoder.decode(ServerConfig.self, from: Data(body.utf8))
    }

    private let chosen = PhotoFilter(rating: 4, camera: "Canon EOS R6", place: "Lisbon, Lisbon District, Portugal", placeName: "Lisbon, Portugal")

    private func query(_ i: Int) throws -> [String: String] {
        let asked = try XCTUnwrap(Told.asked.value.indices.contains(i) ? Told.asked.value[i] : nil)
        let items = try XCTUnwrap(URLComponents(string: asked)).queryItems ?? []
        return Dictionary(items.map { ($0.name, $0.value ?? "") }, uniquingKeysWith: { a, _ in a })
    }

    func testOnlyTheNASOwnPhotosOfANASThatCanAreFiltered() throws {
        XCTAssertEqual(PhotoFeed(try config(#", "photo_filters": true"#), filter: chosen).filter, chosen)
        XCTAssertFalse(PhotoFeed(try config(""), filter: chosen).filter.isOn)
        let immich = #"{"version": "0.52.0", "me": {"name": "Ana", "role": "viewer", "owner": false, "folders": [], "rights": []}, "immich": true, "inbox": "Inbox", "categories": [], "thumb_exts": [], "photo_filters": true}"#
        XCTAssertFalse(PhotoFeed(try NasbyClient.decoder.decode(ServerConfig.self, from: Data(immich.utf8)), filter: chosen).filter.isOn)
    }

    func testTheMonthsTheirPhotosTheSearchAndTheChoicesAreAskedWithTheFilter() async throws {
        let c = nas("{}")
        _ = try? await c.photoMonths(nas: true, kind: "", screenshots: true, exclude: [], filter: chosen)
        _ = try? await c.nasPhotos(month: "2026-06", after: nil, kind: "photos", screenshots: true, exclude: [], filter: chosen)
        _ = try? await c.pictureSearch("boat", kind: "", filter: chosen)
        _ = try? await c.photoChoices(PhotoFeed(try config(#", "photo_filters": true"#), kind: "videos", filter: chosen))
        for (i, path) in ["/api/photos/nas/months", "/api/photos/nas", "/api/pictures/search", "/api/photos/filters"].enumerated() {
            XCTAssertTrue(Told.asked.value[i].hasPrefix(path + "?"), Told.asked.value[i])
            let sent = try query(i)
            XCTAssertEqual(sent["rating"], "4")
            XCTAssertEqual(sent["camera"], "Canon EOS R6")
            // The NAS's own word for the place, not what it's called on screen
            XCTAssertEqual(sent["place"], "Lisbon, Lisbon District, Portugal")
            XCTAssertNil(sent["lens"])
        }
        XCTAssertEqual(try query(1)["month"], "2026-06")
        XCTAssertEqual(try query(3)["kind"], "videos")
    }

    func testWhatCanBeChosenIsReadAsTheNASSaysIt() async throws {
        let c = nas(#"{"ratings": {"1": 2, "2": 2, "3": 2, "4": 1, "5": 0}, "places": [{"name": "Lisbon, Portugal", "value": "Lisbon, Lisbon District, Portugal", "count": 4}], "cameras": [{"name": "Canon EOS R6", "count": 4}], "lenses": []}"#)
        let got = try await c.photoChoices(PhotoFeed(try config(#", "photo_filters": true"#)))
        XCTAssertTrue(got.isAny)
        XCTAssertEqual(got.places.first?.value, "Lisbon, Lisbon District, Portugal")
        XCTAssertFalse(PhotoChoices(ratings: ["1": 0], places: [], cameras: [], lenses: []).isAny)
    }

    @MainActor func testThereIsNoEntryWhereNothingCanBeFilteredUnlessAFilterIsOn() {
        let model = PhotoFiltering()
        XCTAssertFalse(model.offered)
        model.choices = PhotoChoices(ratings: ["1": 0], places: [], cameras: [], lenses: [])
        XCTAssertFalse(model.offered)
        model.filter.rating = 2
        XCTAssertTrue(model.offered)
    }

    func testWhatIsOnIsSaidInOneShortLine() {
        XCTAssertEqual(PhotoFilter().inShort, "")
        XCTAssertEqual(PhotoFilter(rating: 5).inShort, "5 stars")
        XCTAssertEqual(PhotoFilter(rating: 1).inShort, "1+ star")
        XCTAssertEqual(PhotoFilter(camera: "Canon EOS R6 Mark II").inShort, "Canon EOS R6 Ma…")
        XCTAssertEqual(chosen.inShort, "3 filters")
        XCTAssertEqual(PhotoFilter(place: "x", placeName: "Lisbon, Portugal").inShort(tight: true), "1 filter")
        XCTAssertEqual(PhotoFilter(rating: 4).inShort(tight: true), "4+ stars")
        XCTAssertEqual(chosen.words, ["4+ stars", "Lisbon, Portugal", "Canon EOS R6"])
        XCTAssertEqual(chosen.without(0).rating, 0)
        XCTAssertEqual(chosen.without(1).place, "")
        XCTAssertEqual(chosen.without(2).camera, "")
        XCTAssertEqual(PhotoFiltering.count(1, kind: "videos"), "1 video")
        XCTAssertEqual(PhotoFiltering.count(28, kind: ""), "28 photos")
    }
}
