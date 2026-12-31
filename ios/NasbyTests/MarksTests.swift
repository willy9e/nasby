import XCTest
@testable import Nasby

/// Favorites and the archive: what an older NAS sends, what's asked and sent, what's offered for which picture,
/// Undo, and what leaves the timeline. No server needed: the replies are made here.
final class MarksTests: XCTestCase {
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
            if url.path != "/api/health" {
                Self.asked.value.append([url.path, url.query].compactMap { $0 }.joined(separator: "?"))
                if !body.isEmpty { Self.sent.value.append(body) }
            }
            let reply = url.path == "/api/health" ? (200, #"{"ok": true, "version": "0.47.0"}"#) : Self.answer.value(request, body)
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

    /// Takes every mark it's sent, for all the files named.
    private static let takes: @Sendable (URLRequest, String) -> (status: Int, body: String) = { _, body in
        let ids = (try? JSONSerialization.jsonObject(with: Data(body.utf8)) as? [String: Any])?["ids"] as? [Int] ?? []
        return (200, #"{"ok": true, "ids": \#(ids)}"#)
    }

    private func nas(_ answer: @escaping @Sendable (URLRequest, String) -> (status: Int, body: String) = MarksTests.takes) -> NasbyClient {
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
        for _ in 0..<200 where !isSo() { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    private func photo(_ id: Int, favorite: Bool? = false, archived: Bool? = false, video: Bool = false) -> Shot {
        let url = URL(string: "http://nas:8484/x")!
        var shot = Shot(id: "n\(id)", home: .nas(id), name: "IMG_\(id).jpg", isVideo: video, thumb: url, big: url)
        (shot.favorite, shot.archived) = (favorite, archived)
        return shot
    }

    private func config(_ extra: String = "", folders: String = "[]") throws -> ServerConfig {
        let body = #"{"version": "0.46.2", "me": {"name": "Ana", "role": "editor", "owner": false, "folders": \#(folders)}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []\#(extra)}"#
        return try NasbyClient.decoder.decode(ServerConfig.self, from: Data(body.utf8))
    }

    // ---------------------------------------------------------------- reading

    func testAnOlderNASSaysNothingOfMarksAndIsReadAsBefore() throws {
        XCTAssertFalse(try config().marksPhotos)
        XCTAssertTrue(try config(#", "photo_marks": true"#).marksPhotos)
        let old = #"{"items": [{"id": 1, "name": "a.jpg", "kind": "image", "path": "a.jpg"}], "next": null}"#
        let new = #"{"items": [{"id": 1, "name": "a.jpg", "kind": "image", "path": "a.jpg", "favorite": true, "archived": false}], "next": null}"#
        let was = try NasbyClient.decoder.decode(NasPhotos.self, from: Data(old.utf8)).items[0]
        let now = try NasbyClient.decoder.decode(NasPhotos.self, from: Data(new.utf8)).items[0]
        XCTAssertNil(was.favorite)
        XCTAssertNil(was.archived)
        XCTAssertEqual([now.favorite, now.archived], [true, false])
        let item = try NasbyClient.decoder.decode(Item.self, from: Data(#"{"id": 2, "path": "", "name": "b.jpg"}"#.utf8))
        XCTAssertNil(item.favorite)
        let face = try NasbyClient.decoder.decode(PersonPage.Picture.self, from: Data(#"{"id": 3, "name": "c.jpg", "path": "c.jpg", "face": 1, "favorite": true}"#.utf8))
        XCTAssertEqual(face.favorite, true)
        XCTAssertEqual(nas().shot(now).favorite, true)
        XCTAssertNil(nas().shot(was).favorite)
    }

    // ---------------------------------------------------------------- what's asked

    func testTheFavoritesAndTheArchiveAreAskedFor() async throws {
        let marks = try config(#", "photo_marks": true"#)
        let favorites = PhotoFeed(marks, kind: "favorites"), archive = PhotoFeed(marks, archived: true)
        XCTAssertEqual(favorites.kind, "")
        XCTAssertTrue(favorites.favorites && !favorites.archived)
        XCTAssertTrue(archive.archived && !archive.favorites)
        let older = PhotoFeed(try config(), kind: "favorites", archived: true)
        XCTAssertFalse(older.favorites || older.archived)
        XCTAssertEqual(older.kind, "")

        let client = nas { _, _ in (200, #"{"items": [], "months": [], "next": null}"#) }
        _ = try await client.nasPhotos(month: "2026-12", after: nil, kind: "", screenshots: true, exclude: [], favorites: true)
        _ = try await client.photoMonths(nas: true, kind: "", screenshots: true, exclude: [], archived: true)
        _ = try await client.nasPhotos(month: "2026-12", after: nil, kind: "", screenshots: true, exclude: [])
        let asked = Told.asked.value
        XCTAssertTrue(asked[0].contains("favorites=1") && !asked[0].contains("archived"))
        XCTAssertTrue(asked[1].contains("archived=1") && !asked[1].contains("favorites"))
        XCTAssertFalse(asked[2].contains("favorites") || asked[2].contains("archived"))
    }

    func testAMarkSaysOnlyWhatItChanges() async throws {
        let client = nas()
        let done = try await client.markPhotos([4, 5], favorite: true)
        XCTAssertEqual(done, [4, 5])
        _ = try await client.markPhotos([4], archived: false)
        XCTAssertEqual(Told.asked.value, ["/api/photos/marks", "/api/photos/marks"])
        XCTAssertEqual(try sent(0), ["ids": [4, 5], "favorite": true])
        XCTAssertEqual(try sent(1), ["ids": [4], "archived": false])
    }

    // ---------------------------------------------------------------- what's offered

    func testWhatIsOfferedForWhichPicture() throws {
        let marks = try config(#", "photo_marks": true"#)
        XCTAssertTrue(photo(1).markable(on: marks))
        XCTAssertFalse(photo(1).markable(on: try config()))                                     // an older NAS
        XCTAssertFalse(photo(1).markable(on: try config(#", "photo_marks": true"#, folders: #"["House"]"#)))    // kept to some folders
        XCTAssertFalse(photo(1, favorite: nil, archived: nil).markable(on: marks))              // one this account can't open
        let url = URL(string: "http://nas:8484/x")!
        XCTAssertFalse(Shot(id: "ia", home: .immich("a"), name: "", isVideo: false, thumb: url, big: url).markable(on: marks))
    }

    /// Somebody else added it to one's own album, from a folder this account can't open: it comes without its folder.
    @MainActor func testAPhotoWithoutItsFolderIsHadThroughTheAlbum() {
        let own = AlbumPage.Info(id: 7, name: "Trip", mine: true), theirs = AlbumPage.Info(id: 8, name: "Trip", mine: false)
        let mine = Item(id: 1, path: "Pictures/a.jpg", name: "a.jpg", kind: "image"), hidden = Item(id: 2, path: "", name: "b.jpg", kind: "image")
        XCTAssertTrue(PhotoAlbumView.isOwnFile(mine, in: own))
        XCTAssertFalse(PhotoAlbumView.isOwnFile(hidden, in: own))
        XCTAssertFalse(PhotoAlbumView.isOwnFile(mine, in: theirs))
        var shot = nas().shot(hidden)
        shot.inAlbum = AlbumFile(album: 7, item: hidden)
        let can = ShotPowers([shot], me: nil, album: own)
        XCTAssertFalse(can.files || can.organizes || can.deletes || can.links || can.marks)
        XCTAssertTrue(can.takesOut)
    }

    // ---------------------------------------------------------------- doing and undoing

    func testTheWords() {
        let two = [photo(1), photo(2)], mixed = [photo(1), photo(2, video: true), photo(3)]
        XCTAssertEqual(ShotDeeds.words(.favorite, true, of: mixed, say: .counted), "3 items added to Favorites")
        XCTAssertEqual(ShotDeeds.words(.favorite, false, of: [photo(1)], say: .counted), "1 photo taken out of Favorites")
        XCTAssertEqual(ShotDeeds.words(.archived, true, of: [photo(1, video: true)], say: .counted), "1 video archived")
        XCTAssertEqual(ShotDeeds.words(.archived, false, of: two, say: .counted), "2 photos back in Photos")
        XCTAssertEqual(ShotDeeds.words(.archived, true, of: two, say: .one), "Archived")
        XCTAssertEqual(ShotDeeds.words(.archived, false, of: two, say: .one), "Back in Photos")
        XCTAssertNil(ShotDeeds.words(.favorite, true, of: two, say: .one))
    }

    @MainActor func testUndoPutsEachBackAsItWas() async throws {
        let session = Session(signedInTo: nas()), deeds = ShotDeeds()
        var heard: [ShotDeeds.News] = []
        deeds.set(.favorite, true, of: [photo(1, favorite: true), photo(2), photo(3)], say: .counted, with: session) { heard.append($0) }
        await until { !heard.isEmpty }
        XCTAssertEqual(try sent(0), ["ids": [2, 3], "favorite": true])         // the one that was so already isn't sent
        XCTAssertEqual(heard[0].ids, ["n1", "n2", "n3"])
        XCTAssertEqual(deeds.said?.words, "3 photos added to Favorites")
        XCTAssertEqual(deeds.said?.act?.title, "Undo")
        deeds.said?.act?.run()
        await until { Told.sent.value.count == 2 }
        XCTAssertEqual(try sent(1), ["ids": [2, 3], "favorite": false])        // and keeps its heart
        await until { heard.last?.what == .favorite(false) }
    }

    @MainActor func testARefusedHeartGoesBackAndSaysWhy() async {
        let session = Session(signedInTo: nas { _, _ in (403, #"{"detail": "Your account has no Photos page"}"#) }), deeds = ShotDeeds()
        var heard: [ShotDeeds.News.What] = []
        deeds.set(.favorite, true, of: [photo(1)], say: .nothing, with: session) { heard.append($0.what) }
        XCTAssertEqual(heard, [.favorite(true)])                               // at once
        await until { deeds.problem != nil }
        XCTAssertEqual(heard, [.favorite(true), .favorite(false)])
        XCTAssertNil(deeds.said)
    }

    @MainActor func testASecondTapWhileOneIsOnItsWayAsksNothing() async {
        let session = Session(signedInTo: nas()), deeds = ShotDeeds()
        var heard = 0
        deeds.set(.archived, true, of: [photo(1)], say: .one, with: session) { _ in heard += 1 }
        deeds.set(.archived, true, of: [photo(1)], say: .one, with: session) { _ in heard += 1 }
        await until { deeds.marking.isEmpty }
        XCTAssertEqual(Told.sent.value.count, 1)
        XCTAssertEqual(heard, 1)
        XCTAssertEqual(deeds.said?.words, "Archived")
    }

    // ---------------------------------------------------------------- what leaves

    @MainActor func testArchivedOnesLeaveTheTimelineAndItsCounts() {
        XCTAssertTrue(PhotosView.belongs(photo(1), archive: false, favorites: false))
        XCTAssertFalse(PhotosView.belongs(photo(1, archived: true), archive: false, favorites: false))
        XCTAssertTrue(PhotosView.belongs(photo(1, archived: true), archive: true, favorites: false))
        XCTAssertFalse(PhotosView.belongs(photo(1), archive: false, favorites: true))
        XCTAssertFalse(PhotosView.belongs(photo(1, favorite: true, archived: true), archive: false, favorites: true))
        XCTAssertTrue(PhotosView.belongs(photo(1, favorite: nil, archived: nil), archive: false, favorites: false))     // an older NAS

        let timeline = Timeline()
        timeline.set(shots: [photo(1), photo(2), photo(3)])
        timeline.change(["n2"]) { $0.archived = true }
        timeline.drop(Set(timeline.shots.filter { !PhotosView.belongs($0, archive: false, favorites: false) }.map(\.id)))
        XCTAssertEqual(timeline.shots.map(\.id), ["n1", "n3"])
        XCTAssertEqual(timeline.sections.map(\.count), [2])
    }

    /// In the timeline an archived one is gone from the viewer too, in the archive one that's put back, and in an
    /// album or among a person's photos neither.
    func testWhereTheViewerGoesOn() {
        let archived = ShotDeeds.News(what: .archived(true), ids: ["n1"]), back = ShotDeeds.News(what: .archived(false), ids: ["n1"])
        XCTAssertTrue(archived.isGone(.blur, leaving: true))
        XCTAssertFalse(back.isGone(.blur, leaving: true))
        XCTAssertTrue(back.isGone(.blur, leaving: false))
        XCTAssertFalse(archived.isGone(.blur))
        XCTAssertFalse(ShotDeeds.News(what: .favorite(false), ids: ["n1"]).isGone(.blur, leaving: true))
    }
}
