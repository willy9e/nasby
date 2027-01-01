import XCTest
@testable import Nasby

/// Dates, places, stars and birthdays set by hand: the camera's clock in any zone, what's sent, Undo, what's said
/// when only some were changed, and what a NAS that can't yet do it is like. No server needed: the replies are made here.
final class DetailsTests: XCTestCase {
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

    /// Changes all it's sent, and says how to take each back.
    private static let takes: @Sendable (URLRequest, String) -> (status: Int, body: String) = { request, body in
        let sent = try? JSONSerialization.jsonObject(with: Data(body.utf8)) as? [String: Any]
        if request.url?.path == "/api/photos/details/undo" {
            let ids = (sent?["undo"] as? [[String: Any]])?.compactMap { $0["id"] as? Int } ?? []
            return (200, #"{"ok": true, "ids": \#(ids)}"#)
        }
        let ids = sent?["ids"] as? [Int] ?? []
        let undo = ids.map { #"{"id": \#($0), "taken": null}"# }.joined(separator: ",")
        return (200, #"{"ok": true, "ids": \#(ids), "undo": [\#(undo)]}"#)
    }

    private func nas(_ answer: @escaping @Sendable (URLRequest, String) -> (status: Int, body: String) = DetailsTests.takes) -> NasbyClient {
        Told.answer.value = answer
        Told.asked.value = []
        Told.sent.value = []
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func sent(_ i: Int) throws -> NSDictionary {
        let body = try XCTUnwrap(Told.sent.value.indices.contains(i) ? Told.sent.value[i] : nil)
        return try XCTUnwrap(JSONSerialization.jsonObject(with: Data(body.utf8)) as? NSDictionary)
    }

    @MainActor private func until(_ line: UInt = #line, _ isSo: () -> Bool) async {
        for _ in 0..<400 where !isSo() { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    private func photo(_ id: Int, video: Bool = false) -> Shot {
        let url = URL(string: "http://nas:8484/x")!
        return Shot(id: "n\(id)", home: .nas(id), name: "IMG_\(id).jpg", isVideo: video, thumb: url, big: url)
    }

    private func config(_ extra: String = "", folders: String = "[]", rights: String = #"["organize"]"#) throws -> ServerConfig {
        let body = #"{"version": "0.52.0", "me": {"name": "Ana", "role": "editor", "owner": false, "folders": \#(folders), "rights": \#(rights)}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []\#(extra)}"#
        return try NasbyClient.decoder.decode(ServerConfig.self, from: Data(body.utf8))
    }

    private func inZone(_ name: String, _ run: () throws -> Void) rethrows {
        let was = ProcessInfo.processInfo.environment["TZ"]
        func set(_ zone: String?) {
            if let zone { setenv("TZ", zone, 1) } else { unsetenv("TZ") }
            NSTimeZone.resetSystemTimeZone()
        }
        set(name)
        defer { set(was) }
        try run()
    }

    // ---------------------------------------------------------------- the camera's clock

    func testWhatTheCameraWroteIsShownAndSentAsItStandsInAnyZone() throws {
        for zone in ["Pacific/Auckland", "America/Los_Angeles", "Europe/Lisbon"] {
            try inZone(zone) {
                for written in ["2026-06-20T09:00:00", "2026:06:20 09:00:00", "2026-06-20T09:00"] {
                    let wall = try XCTUnwrap(WallClock.date(written))
                    XCTAssertEqual(WallClock.text(wall), "2026-06-20T09:00", zone)
                    XCTAssertEqual(Calendar.current.dateComponents([.day, .hour], from: WallClock.here(wall)), DateComponents(day: 20, hour: 9), zone)
                    XCTAssertEqual(PhotoChange(taken: .at(wall)).body["taken"]?.text, "2026-06-20T09:00", zone)
                }
                // A list's date of it was read as this phone's time, and comes back with the same numbers
                XCTAssertEqual(WallClock.text(WallClock.date(moment: try XCTUnwrap(Dates.parse("2026-06-20T09:00:00")))), "2026-06-20T09:00", zone)
            }
        }
    }

    func testAFilesDateIsAMomentAndReadByThisPhonesClock() throws {
        try inZone("Pacific/Auckland") {
            XCTAssertEqual(WallClock.text(try XCTUnwrap(WallClock.date("2026-06-20T09:00:00Z"))), "2026-06-20T21:00")
        }
        try inZone("America/New_York") {
            XCTAssertEqual(WallClock.text(try XCTUnwrap(WallClock.date("2026-06-20T09:00:00Z"))), "2026-06-20T05:00")
        }
    }

    func testAnHourAZoneSkipsIsAnHourLikeAnyOther() throws {
        try inZone("Europe/Lisbon") {
            XCTAssertEqual(WallClock.text(try XCTUnwrap(WallClock.date("2026-03-29T01:30:00"))), "2026-03-29T01:30")
        }
    }

    // ---------------------------------------------------------------- what's sent

    func testOnlyWhatIsChangedIsSent() throws {
        func json(_ change: PhotoChange) throws -> NSDictionary {
            try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(J.o(change.body))) as? NSDictionary)
        }
        XCTAssertEqual(try json(PhotoChange(taken: .shift(-1500))), ["shift": -1500])
        XCTAssertEqual(try json(PhotoChange(taken: .camera)), ["taken": NSNull()])
        XCTAssertEqual(try json(PhotoChange(place: .at(Spot(lat: 38.5, lon: -9.25)))), ["place": ["lat": 38.5, "lon": -9.25]])
        XCTAssertEqual(try json(PhotoChange(place: PhotoChange.Place.none)), ["place": false])
        XCTAssertEqual(try json(PhotoChange(place: .camera)), ["place": NSNull()])
        XCTAssertEqual(try json(PhotoChange(rating: 0)), ["rating": 0])
    }

    func testTheUndoListGoesBackAsItCame() async throws {
        let undo = #"[{"id": 1, "taken": null}, {"id": 2, "rating": 3}, {"id": 3, "place": false}]"#
        let client = nas { _, _ in (200, #"{"ok": true, "ids": [1, 2, 3], "undo": \#(undo)}"#) }
        let got = try await client.changePhotos([1, 2, 3], PhotoChange(rating: 5))
        try await client.undoPhotos(try XCTUnwrap(got.undo))
        let back = try XCTUnwrap(try sent(1)["undo"] as? NSArray)
        XCTAssertEqual(back, try JSONSerialization.jsonObject(with: Data(undo.utf8)) as? NSArray)
    }

    // ---------------------------------------------------------------- doing it

    @MainActor func testManyGoInPiecesWithOneUndoForAll() async throws {
        let session = Session(signedInTo: nas()), deeds = ShotDeeds()
        var heard: [ShotDeeds.News] = []
        let shots = (1...5001).map { photo($0) }
        let why = await deeds.setDetails(DetailsAsk(field: .taken, shots: shots), PhotoChange(taken: .shift(60)), with: session) { heard.append($0) }
        XCTAssertNil(why)
        XCTAssertEqual(Told.asked.value, ["/api/photos/details", "/api/photos/details"])
        XCTAssertEqual((try sent(1)["ids"] as? [Int]), [5001])
        XCTAssertEqual(deeds.said?.words, "Date changed for 5,001 photos")
        XCTAssertEqual(heard.map(\.what), [.edited(.taken)])
        XCTAssertEqual(heard[0].ids.count, 5001)
        deeds.said?.act?.run()
        await until { heard.count == 2 }
        XCTAssertEqual(Told.asked.value.filter { $0 == "/api/photos/details/undo" }.count, 2)
    }

    @MainActor func testWhatWasNotChangedIsSaid() async throws {
        let session = Session(signedInTo: nas { _, _ in (200, #"{"ok": true, "ids": [1], "undo": [{"id": 1}]}"#) }), deeds = ShotDeeds()
        let why = await deeds.setDetails(DetailsAsk(field: .rating, shots: [photo(1), photo(2), photo(3)], left: 2), PhotoChange(rating: 4), with: session) { _ in }
        XCTAssertNil(why)
        XCTAssertEqual(deeds.said?.words, "1 photo: 4 stars; 2 couldn't be changed; 2 of the selected stay as they were")
    }

    @MainActor func testRefusedAllIsAsItWasAndTheSheetSaysWhy() async throws {
        let session = Session(signedInTo: nas { _, _ in (403, #"{"detail": "Your account may not change these"}"#) }), deeds = ShotDeeds()
        var heard = 0
        let why = await deeds.setDetails(DetailsAsk(field: .place, shots: [photo(1)]), PhotoChange(place: .camera), with: session) { _ in heard += 1 }
        XCTAssertEqual(why, "Your account may not change these")
        XCTAssertNil(deeds.said)
        XCTAssertEqual(heard, 0)
    }

    @MainActor func testASecondTapWhileTheFirstIsOnItsWayDoesNothing() async throws {
        let session = Session(signedInTo: nas()), deeds = ShotDeeds(), ask = DetailsAsk(field: .rating, shots: [photo(7)])
        async let first = deeds.setDetails(ask, PhotoChange(rating: 1), with: session) { _ in }
        async let second = deeds.setDetails(ask, PhotoChange(rating: 1), with: session) { _ in }
        _ = await (first, second)
        XCTAssertEqual(Told.asked.value.count, 1)
    }

    func testTheWebsWords() {
        let two = [photo(1), photo(2, video: true)], one = [photo(1)]
        XCTAssertEqual(ShotDeeds.words(PhotoChange(place: .at(Spot(lat: 1, lon: 2))), place: "Lisbon", of: two), "2 items: Lisbon")
        XCTAssertEqual(ShotDeeds.words(PhotoChange(place: .at(Spot(lat: 1, lon: 2))), place: nil, of: one), "Place changed for 1 photo")
        XCTAssertEqual(ShotDeeds.words(PhotoChange(place: PhotoChange.Place.none), place: nil, of: one), "Place removed from 1 photo")
        XCTAssertEqual(ShotDeeds.words(PhotoChange(place: .camera), place: nil, of: one), "1 photo back to the camera's place")
        XCTAssertEqual(ShotDeeds.words(PhotoChange(taken: .camera), place: nil, of: one), "1 photo back to the camera's date")
        XCTAssertEqual(ShotDeeds.words(PhotoChange(rating: 0), place: nil, of: one), "Stars taken off 1 photo")
    }

    // ---------------------------------------------------------------- what's offered, and what a NAS can't yet

    func testOnlyAFileOfItsOwnThatMayBeOrganizedIsChanged() throws {
        let able = try config(#", "photo_details": true"#)
        var file = photo(1)
        file.file = try NasbyClient.decoder.decode(Item.self, from: Data(#"{"id": 1, "name": "a.jpg", "path": "Photos/a.jpg"}"#.utf8))
        XCTAssertTrue(file.editsDetails(able))
        XCTAssertFalse(file.editsDetails(try config()))
        XCTAssertFalse(file.editsDetails(try config(#", "photo_details": true"#, rights: "[]")), "without the right to organize")
        var lent = file
        lent.inAlbum = AlbumFile(album: 4, item: try XCTUnwrap(file.file))
        XCTAssertFalse(lent.editsDetails(able))
        let url = URL(string: "http://nas:8484/x")!
        XCTAssertFalse(Shot(id: "ia", home: .immich("a"), name: "a.jpg", isVideo: false, thumb: url, big: url).editsDetails(able))
    }

    func testTheTownsAndAPlacesName() async throws {
        let client = nas { request, _ in
            request.url?.path == "/api/places/towns"
                ? (200, #"{"ready": true, "towns": [{"name": "Lisbon", "region": "Lisbon", "country": "Portugal", "lat": 38.7, "lon": -9.1}]}"#)
                : (200, #"{"ready": true, "name": "Lisbon, Portugal"}"#)
        }
        let towns = try await client.towns("lis")
        XCTAssertEqual(towns.towns.map(\.whereabouts), ["Lisbon, Portugal"])
        let name = await client.placeName(Spot(lat: 38.7, lon: -9.1))
        XCTAssertEqual(name, "Lisbon, Portugal")
    }

    func testANasWithoutTheTownsAddressIsNoError() async throws {
        let client = nas { _, _ in (404, #"{"detail": "Not Found"}"#) }
        let towns = try await client.towns("lis")
        XCTAssertFalse(towns.ready)
        let name = await client.placeName(Spot(lat: 1, lon: 2))
        XCTAssertNil(name)
    }

    // ---------------------------------------------------------------- ages, and what's forgotten

    func testHowOldTheyWere() throws {
        let day = try XCTUnwrap(WallClock.date("2026-06-20T09:00:00"))
        XCTAssertEqual(WallClock.age(born: "2019-06-20", at: day), 7)
        XCTAssertEqual(WallClock.age(born: "2019-06-21", at: day), 6)
        XCTAssertNil(WallClock.age(born: "2027-01-01", at: day))
        XCTAssertNil(WallClock.age(born: nil, at: day))
        let faces = try NasbyClient.decoder.decode([FoundFace].self, from: Data(
            #"[{"id": 1, "person_id": 1, "name": "Emma", "birthday": "2019-01-01"}, {"id": 2, "person_id": 2, "name": "Noah"}]"#.utf8))
        XCTAssertEqual(FoundFace.names(in: faces, at: day), ["Emma, 7", "Noah"])
    }

    func testPlacesUsedLatelyAreFiveAndForgottenAtSignOut() throws {
        let defaults = try XCTUnwrap(UserDefaults(suiteName: "details-tests"))
        defaults.removePersistentDomain(forName: "details-tests")
        for i in 1...6 { RecentPlaces.keep(Town(name: "Town \(i)", lat: 1, lon: 2), in: defaults) }
        RecentPlaces.keep(Town(name: "Town 4", lat: 1, lon: 2), in: defaults)
        XCTAssertEqual(RecentPlaces.kept(in: defaults).map(\.name), ["Town 4", "Town 6", "Town 5", "Town 3", "Town 2"])
        RecentSearches.forget(in: defaults)
        XCTAssertEqual(RecentPlaces.kept(in: defaults), [])
    }
}
