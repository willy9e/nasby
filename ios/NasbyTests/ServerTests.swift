import CryptoKit
import FileProvider
import XCTest
#if os(iOS)
import UIKit
#endif
@testable import Nasby

/// The client against a real Nasby: ios/dev/test_server.py, which the simulator reaches at
/// localhost:8484. Each test is skipped when that server isn't running.
final class ServerTests: XCTestCase {
    static let base = URL(string: ProcessInfo.processInfo.environment["NASBY_TEST_URL"] ?? "http://localhost:8484")!
    static let password = "Correct-Horse-42-Battery"       // the test server's, from test_server.py
    static let signedIn = Locked<String?>(nil)

    /// A client that's signed in. One sign-in serves every test: wrong passwords and many sign-ins lock an address out.
    func client() async throws -> NasbyClient {
        let c = NasbyClient(base: Self.base, token: Self.signedIn.value)
        do {
            _ = try await c.health()
        } catch {
            throw XCTSkip("The test server isn't running at \(Self.base): python ios/dev/test_server.py")
        }
        if c.token == nil {
            try await c.login(password: Self.password)
            Self.signedIn.value = c.token
        }
        return c
    }

    /// The one sign-in is given back, so runs don't pile up among the browsers signed in.
    override class func tearDown() {
        if let token = signedIn.value {
            let c = NasbyClient(base: base, token: token), done = DispatchSemaphore(value: 0)
            Task.detached { await c.logout(); done.signal() }
            _ = done.wait(timeout: .now() + 5)
            signedIn.value = nil
        }
        super.tearDown()
    }

    func testHealthAndSignInState() async throws {
        let c = try await client()
        let h = try await c.health()
        XCTAssertTrue(h.ok)
        XCTAssertFalse(h.version.isEmpty)
        let s = try await NasbyClient(base: Self.base).authState()
        XCTAssertFalse(s.needsPassword)
        XCTAssertEqual(s.signedIn, false)
    }

    func testWithoutASessionItSaysSo() async throws {
        _ = try await client()
        do {
            _ = try await NasbyClient(base: Self.base).config()
            XCTFail("config came back without signing in")
        } catch {
            XCTAssertEqual(error as? APIError, .notSignedIn)
        }
    }

    func testNothingThere() async {
        do {
            _ = try await NasbyClient(base: URL(string: "http://localhost:9")!).health()
            XCTFail("something answered on port 9")
        } catch {
            guard case .unreachable = error as? APIError else { return XCTFail("\(error)") }
        }
    }

    func testConfigAndHome() async throws {
        let c = try await client()
        let cfg = try await c.config()
        XCTAssertTrue(cfg.me.owner)
        XCTAssertFalse(cfg.categories.isEmpty)
        XCTAssertTrue(cfg.thumbExts.contains(".pdf"))
        let side = try await c.sidebar()
        XCTAssertEqual(side.version, cfg.version)
        XCTAssertEqual(side.disk?.total, 16_000_000_000_000)
        let due = try await c.deadlines()
        XCTAssertTrue(due.contains { $0.name.contains("Northwind") || ($0.title ?? "").contains("Northwind") }, "\(due)")
        XCTAssertEqual(due.map(\.daysLeft), due.map(\.daysLeft).sorted())
        let groups = try await c.suggestionGroups()
        // The dentist's scan. An older NAS also offers to file the two audiobooks' four files under Music by their tags.
        XCTAssertTrue([1, 5].contains(groups.total), "\(groups.total)")
        let recent = try await c.recent(limit: 5)
        XCTAssertEqual(recent.count, 5)
    }

    func testBrowse() async throws {
        let c = try await client()
        let top = try await c.browse()
        XCTAssertTrue(top.folders.map(\.name).contains("Documents"))
        XCTAssertTrue(top.folders.map(\.name).contains("Empty folder"))
        let home = try await c.browse("Documents/Home")
        XCTAssertEqual(Set(home.files.map(\.name)), ["Home insurance policy.pdf", "Paint colors.txt", "Measurements & notes #1.csv"])
        let it = try await c.item(home.files[0].id)
        XCTAssertEqual(it.id, home.files[0].id)
        XCTAssertNotNil(it.mtime)
    }

    func testSearch() async throws {
        let c = try await client()
        let r = try await c.search(SearchQuery(text: "electric"))
        XCTAssertTrue(r.results.contains { $0.name.contains("Northwind") }, "\(r.results.map(\.name))")
        let pdfs = try await c.search(SearchQuery(folder: "Bills", sort: .name))
        XCTAssertEqual(pdfs.total, 2)
        let f = try await c.facets(SearchQuery())
        XCTAssertFalse(f.kind.isEmpty)
        let s = try await c.suggest("sour")
        XCTAssertTrue(s.files.contains { $0.name == "Sourdough.md" }, "\(s.files.map(\.name))")
    }

    /// Tags add up on the NAS too: what it counts beside a tag, with one already picked, is how
    /// many files picking that one as well leaves. And its smallest-first order.
    func testTagsNarrowTogether() async throws {
        let c = try await client()
        var q = SearchQuery(tag: "bill", sort: .smallest)
        let bills = try await c.search(q)
        XCTAssertGreaterThan(bills.total, 1)
        let sizes = bills.results.map { $0.size ?? 0 }
        XCTAssertEqual(sizes, sizes.sorted())
        let water = try await c.facets(q).tag.first { $0.v == "water" }
        q.tags = ["bill", "water"]
        let both = try await c.search(q)
        XCTAssertEqual(both.total, try XCTUnwrap(water).n)
        XCTAssertLessThan(both.total, bills.total)
        XCTAssertTrue(both.results.allSatisfy { Set(["bill", "water"]).isSubset(of: Set($0.tags ?? [])) })
    }

    func testAFilesBytesAndThumbnail() async throws {
        let c = try await client()
        let home = try await c.browse("Documents/Home")
        let txt = try XCTUnwrap(home.files.first { $0.name == "Paint colors.txt" })
        let text = String(decoding: try await c.data(c.fileURL(txt.id)), as: UTF8.self)
        let table = String(decoding: try await c.data(c.fileURL(try XCTUnwrap(home.files.first { $0.type == "csv" }).id)), as: UTF8.self)
        let photos = try await c.browse("Photos/2026").files
        XCTAssertTrue(text.contains("Hale Navy"))
        // a name with & and # in it
        XCTAssertTrue(table.hasPrefix("room,"))
        let photo = try XCTUnwrap(photos.first)
        let thumb = try await c.data(c.thumbURL(photo.id, large: true))
        XCTAssertNotNil(UIImage(data: thumb), "iOS should read the thumbnail (WebP)")
        // a piece of a file, as the video player asks
        var part = c.authorized(c.fileURL(txt.id))
        part.setValue("bytes=0-6", forHTTPHeaderField: "Range")
        let (data, reply) = try await URLSession(configuration: NasbyClient.configuration()).data(for: part)
        XCTAssertEqual((reply as? HTTPURLResponse)?.statusCode, 206)
        XCTAssertEqual(String(decoding: data, as: UTF8.self), "Kitchen")
    }

    func testChangingFiles() async throws {
        let c = try await client()
        let name = "Test \(UUID().uuidString.prefix(8))"
        let made = try await c.newFolder(in: "Empty folder", name: name)
        XCTAssertEqual(made.path, "Empty folder/\(name)")
        // It's on the disk and nothing in it is listed yet: photo backup compares with no such folder
        var unlisted = try await PhotoBackup.unlisted([made.path, "Empty folder/none"], on: c)
        XCTAssertEqual(unlisted, made.path)
        do {
            try await c.newFolder(in: "Empty folder", name: name)
            XCTFail("made the same folder twice")
        } catch {
            guard case .server(status: 409, _) = error as? APIError else { return XCTFail("\(error)") }
        }
        let first = try await c.upload(Data("one".utf8), name: "note & more #1.txt", to: made.path)
        XCTAssertEqual(first.path, "\(made.path)/note & more #1.txt")
        let second = try await c.upload(Data("two".utf8), name: "note & more #1.txt", to: made.path)
        XCTAssertNotEqual(second.path, first.path, "a taken name gets (2)")
        XCTAssertTrue(second.path.contains("(2)"))

        // Browse shows them after the next scan
        var files: [Item] = []
        for _ in 0..<30 where files.count < 2 {
            try await Task.sleep(for: .seconds(1))
            files = try await c.browse(made.path).files
        }
        XCTAssertEqual(files.count, 2)
        // It's sure of that once it's done, and each of these changes has it look again
        for _ in 0..<60 {
            do {
                unlisted = try await PhotoBackup.unlisted([made.path], on: c)
                break
            } catch PhotoBackup.CantCompare.looking { try await Task.sleep(for: .milliseconds(500)) }
        }
        XCTAssertNil(unlisted)
        // And they're really there, as big as it says
        let listing = try await PhotoBackup.listing(of: made.path, in: "Empty folder", hasSent: false, on: c)
        XCTAssertEqual(Set(listing.values.map(\.size)), [3])
        for (size, isSo) in [(3, true), (4, false)] as [(Int64, Bool)] {
            let there = try await PhotoBackup.isThere(listing.values.map { .init(size: size, id: $0.id) }, on: c)
            XCTAssertEqual(there, isSo, "\(size) bytes")
        }
        let isAway = try await PhotoBackup.isAway("Empty folder", on: c)
        XCTAssertFalse(isAway)
        let one = try XCTUnwrap(files.first { $0.name == "note & more #1.txt" })
        let renamed = try await c.rename(item: one.id, to: "renamed \(name).txt")
        XCTAssertEqual(renamed.path, "\(made.path)/renamed \(name).txt")
        let moved = try await c.move(items: [one.id], to: "Empty folder")
        XCTAssertEqual(moved.moved, 1)
        let gone = try await c.trash(items: [one.id], folders: [made.path])
        XCTAssertEqual(gone.trashed, 2, "\(gone.errors)")
        await Self.forget(name, on: c)
    }

    /// Takes what a test made out of the Trash for good, so a run leaves the NAS as it found it.
    static func forget(_ tag: String, on c: NasbyClient) async {
        guard let trash = try? await c.trashList() else { return }
        let mine = trash.items.filter { $0.from.contains(tag) || $0.path.contains(tag) }.map(\.path)
        if !mine.isEmpty { try? await c.deleteForever(mine) }
    }

    /// The same for a file still in its folder: into the Trash once the NAS has listed it, then out of that.
    static func remove(_ tag: String, from folder: String, on c: NasbyClient) async {
        for _ in 0..<20 {
            if let files = try? await c.browse(folder).files.filter({ $0.name.contains(tag) }), !files.isEmpty {
                _ = try? await c.trash(items: files.map(\.id))
                break
            }
            try? await Task.sleep(for: .milliseconds(500))
        }
        await Self.forget(tag, on: c)
    }

    /// The private folders the NAS made for made-up accounts. They stay when an account is deleted, and would pile up under Users run after run.
    static func forgetHomes(_ names: [String], on c: NasbyClient, line: UInt = #line) async throws {
        for name in names {
            // Turned down where the account never came to be, and then there's no folder either
            _ = try? await c.trash(folders: ["Users/\(name)"])
            await forget(name, on: c)
        }
        let left = try await c.browse("Users").folders.map(\.name).filter(names.contains)
        XCTAssertEqual(left, [], "Folders left on the NAS", line: line)
    }

    /// Browse tells only the owner of a locked folder. When something is to go into it, everybody hears that it's locked.
    func testALockedFolderForAnotherAccount() async throws {
        let owner = try await client(), tag = String(UUID().uuidString.prefix(8)), secret = "Aa1-\(UUID().uuidString)"
        let made = try await owner.newFolder(in: "Empty folder", name: "Locked \(tag)").path
        addTeardownBlock {
            try? await owner.stopLocking(made, password: Self.password)
            _ = try? await owner.trash(folders: [made])
            await Self.forget(tag, on: owner)
            for account in (try? await owner.accounts()) ?? [] where account.name == "editor-\(tag)" { try? await owner.deleteAccount(account.id) }
        }
        try await owner.addAccount(name: "editor-\(tag)", password: secret, role: "editor", folders: [])
        let other = NasbyClient(base: Self.base)
        try await other.login(password: secret, name: "editor-\(tag)")
        var way = try await other.way(into: made)
        XCTAssertEqual(way, .open)
        way = try await other.way(into: "\(made)/2026")
        XCTAssertEqual(way, .missing)

        _ = try await owner.lockFolder(made)
        let shown = try await other.browse("Empty folder").folders.map(\.name)
        XCTAssertFalse(shown.contains("Locked \(tag)"))
        way = try await other.way(into: made)
        XCTAssertEqual(way, .locked)
        for (folder, months) in [("a month", [made]), ("a year", ["\(made)/2026-11", "\(made)/2026-12"])] {
            let month = try await PhotoBackup.unlisted(Set(months), on: other)
            XCTAssertEqual(month, months.last, "\(folder) is locked")
        }
        await other.logout()
    }

    func testSendingWithADeviceKey() async throws {
        let c = try await client()
        let key = try await c.makeDeviceKey(name: "Test iPhone", folder: "Inbox")
        // The NAS keeps twenty keys an account: one left behind by every run would fill it
        addTeardownBlock { try? await c.removeDeviceKey(key.id) }
        XCTAssertTrue(key.key.hasPrefix("on_"))
        XCTAssertEqual(key.folder, "Inbox")
        // with the key alone, no session
        let tag = String(UUID().uuidString.prefix(6))
        let sent = try await NasbyClient(base: Self.base).send(Data("from the share sheet".utf8), name: "shared \(tag).txt", key: key.key)
        XCTAssertTrue(sent.ok)
        addTeardownBlock { await Self.remove("shared \(tag)", from: "Inbox", on: c) }
        do {
            try await NasbyClient(base: Self.base).send(Data("x".utf8), name: "x.txt", key: "on_wrong")
            XCTFail("a wrong key was taken")
        } catch {
            XCTAssertEqual(error as? APIError, .notSignedIn)
        }
    }

    /// How the app tells the NAS it has a key from, from another Nasby that answers at the same address.
    func testANASKnowsTheKeysItGave() async throws {
        let c = try await client(), door = NasbyClient(base: Self.base)
        let key = try await c.makeDeviceKey(name: "Test iPhone", folder: "Inbox")
        addTeardownBlock { try? await c.removeDeviceKey(key.id) }
        var known = await door.knows(key: key.key)
        XCTAssertEqual(known, true)
        known = await door.knows(key: "on_" + String(key.key.dropFirst(3).reversed()))
        XCTAssertEqual(known, false)
        try await c.removeDeviceKey(key.id)
        known = await door.knows(key: key.key)
        XCTAssertEqual(known, false, "One that was turned off")
    }

    func testPhotos() async throws {
        let c = try await client()
        let nas = try await c.nasPhotos()
        // 24 photographs, and a show's poster and an audiobook's cover, which are pictures too
        XCTAssertEqual(nas.items.filter { $0.kind == "image" }.count, 26)
        // Two films and five episodes
        XCTAssertEqual(nas.items.filter { $0.kind == "video" }.count, 7)
        XCTAssertNotNil(nas.items[0].taken)
        guard try await c.config().immich else { return }
        let page = try await c.photoTimeline()
        XCTAssertTrue(page.enabled)
        XCTAssertFalse(page.items.isEmpty)
        XCTAssertNotNil(page.next)
        let preview = try await c.data(c.immichThumbURL(page.items[0].id, preview: true))
        XCTAssertNotNil(UIImage(data: preview))
        let found = try await c.photoSearch("hills")
        XCTAssertFalse(found.results.isEmpty)
    }

    func testMusic() async throws {
        let c = try await client()
        let all = try await c.albums()
        // Two records of four songs, and the two audiobooks, which are audio with an artist and an album as well
        XCTAssertEqual(all.albums.count, 4)
        XCTAssertEqual(all.tracks, 12)
        let album = try XCTUnwrap(all.albums.first { $0.artist == "Mira Vale" })
        let tracks = try await c.tracks(artist: album.artist, album: album.album)
        XCTAssertEqual(tracks.count, 4)
        XCTAssertNotNil(tracks[0].title)
        let recent = try await c.recentAlbums()
        XCTAssertFalse(recent.isEmpty)
        _ = try await c.playlists()
    }

    func testVideo() async throws {
        let c = try await client()
        let movies = try await c.browse("Movies").files
        let mp4 = try XCTUnwrap(movies.first { $0.type == "mp4" })
        let mkv = try XCTUnwrap(movies.first { $0.type == "mkv" })
        let plain = try await c.playInfo(mp4.id)
        XCTAssertEqual(plain.video?.height, 720)
        let info = try await c.playInfo(mkv.id)
        XCTAssertEqual(info.kind, "video")
        let s = try await c.startPlay(mkv.id)
        let list = String(decoding: try await c.data(c.playlistURL(s)), as: UTF8.self)
        XCTAssertTrue(list.hasPrefix("#EXTM3U"), list)
        try await c.keepPlaying(s.session, paused: true)
        try await c.keepPlaying(s.session, stop: true)
    }

    /// The NAS's settings pages: read, change one and put it back, an account, a link, the sessions.
    func testNASSettings() async throws {
        let c = try await client()
        let before = try await c.nasSettings()
        XCTAssertGreaterThan(before.values.count, 50)
        let days = Int(before.values["trash_days"]?.number ?? 30)
        let after = try await c.save(settings: ["trash_days": .i(days + 1), "categories": .strings((before.values["categories"]?.list ?? []) + ["iOS test"])])
        XCTAssertEqual(after.values["trash_days"], .i(days + 1))
        XCTAssertTrue(after.values["categories"]?.list.contains("iOS test") == true)
        XCTAssertEqual(after.values["immich_api_key"]?.isSet, before.values["immich_api_key"]?.isSet)
        _ = try await c.save(settings: ["trash_days": .i(days), "categories": .strings(before.values["categories"]?.list ?? [])])

        let docs = try await c.browse("Bills/Utilities")
        let file = try XCTUnwrap(docs.files.first)
        let was = try await c.item(file.id)
        let edited1 = try await c.edit(item: file.id, ["title": "An iOS title", "tags": ["ios", "Test"], "expires": "2027-03-04", "amount": "12.50"])
        XCTAssertEqual(edited1.title, "An iOS title")
        XCTAssertEqual(edited1.tags, ["ios", "test"])
        XCTAssertEqual(edited1.amount, 12.5)
        XCTAssertNotNil(edited1.expires)
        XCTAssertEqual(edited1.locked, true)
        _ = try await c.edit(item: file.id, ["title": .s(was.title ?? ""), "tags": .strings(was.tags ?? []), "expires": was.expires.map { .s(ISO8601DateFormatter.string(from: $0, timeZone: .current, formatOptions: [.withFullDate])) } ?? .null,
                                          "amount": was.amount.map(J.d) ?? .null])
        let back = try await c.item(file.id)
        XCTAssertEqual(back.amount, was.amount)
        XCTAssertEqual(back.expires, was.expires)

        let s = try await c.security()
        XCTAssertFalse(s.twofa)
        XCTAssertTrue(s.sessions.contains { $0.current })

        let name = "ios-\(Int.random(in: 1000...9999))"
        try await c.addAccount(name: name, password: "Violet-Kettle-91-Lantern", role: "viewer", folders: ["Documents"])
        let made = try await c.accounts().first { $0.name == name }
        let account = try XCTUnwrap(made)
        // Kept to a folder it only looks, whatever it's said to be, and from 0.27.0 the NAS answers so. So it may see everything now
        try await c.editAccount(account.id, ["role": "editor", "folders": .strings([]), "disabled": true])
        let edited = try await c.accounts().first { $0.id == account.id }
        XCTAssertEqual(edited?.role, "editor")
        XCTAssertEqual(edited?.disabled, true)
        try await c.deleteAccount(account.id)
        try await Self.forgetHomes([name], on: c)

        let addons = try await c.addons()
        XCTAssertFalse(addons.addons.isEmpty)

        let link = try await c.share(path: "Documents", days: 1)
        XCTAssertNotNil(link.url)
        let shares = try await c.shares()
        let mine = try XCTUnwrap(shares.first { $0.path == "Documents" && $0.live })
        try await c.endShare(mine.id)
        let up = try await c.makeUploadLink(folder: "Inbox", title: "Send files", days: 1)
        XCTAssertNotNil(up.url)
        for l in try await c.uploadLinks() where l.live { try await c.endUploadLink(l.id) }
    }

    /// The pages beyond files: each reply has to decode, and a round trip through albums and the Trash.
    func testMorePages() async throws {
        let c = try await client()
        _ = try await c.suggestions()
        let tasks = try await c.tasks()
        XCTAssertFalse(tasks.tasks.isEmpty)
        let lib = try await c.library()
        XCTAssertEqual(lib.counts.movies, 2)
        let movies = try await c.libraryList("movies")
        XCTAssertEqual(movies.items.count, 2)
        let one = try await c.libraryOne("movies", id: movies.items[0].id)
        XCTAssertEqual(one.files.count, 1)
        XCTAssertEqual(one.n, 1)
        XCTAssertEqual([lib.counts.shows, lib.counts.books, lib.counts.audiobooks], [1, 4, 2])
        // A show: its seasons' episodes in order, and what the files beside it say about it
        let shows = try await c.libraryList("shows", genre: "Mystery")
        XCTAssertEqual(shows.genres, ["Drama", "Mystery"])
        let show = try await c.libraryOne("shows", id: try XCTUnwrap(shows.items.first).id)
        XCTAssertEqual(show.title, "Tidewater")
        XCTAssertEqual(show.rating, 8.1)
        XCTAssertEqual(show.n, 5)
        XCTAssertEqual(LibraryOneView.seasons(show.files).map { $0.files.count }, [3, 2])
        XCTAssertEqual(show.files.first?.overview?.isEmpty, false)
        let none = try await c.libraryList("shows", genre: "Western")
        XCTAssertTrue(none.items.isEmpty)
        // An audiobook that's one long file has its chapters inside it
        let heard = try await c.libraryList("audiobooks", sort: "author")
        XCTAssertEqual(heard.items.map(\.n), [3, 1])
        let chapters = try await c.playInfo(heard.items[1].id).chapters ?? []
        XCTAssertEqual(chapters.map(\.label), ["Casting Off", "The Middle Watch", "Landfall"])
        XCTAssertEqual(chapters.map(\.at), [0, 60, 120])
        let books = try await c.libraryList("books")
        XCTAssertEqual(Set(books.items.compactMap(\.title)), ["Field Guide to Tides", "Lantern Boy 01", "Lantern Boy 02", "The Quiet Shore"])
        let comic = try await c.comic(try XCTUnwrap(books.items.first { $0.title == "Lantern Boy 02" }).id)
        XCTAssertEqual(comic.pages, 6)
        // A book to read: its chapters in order with their sizes and its contents, a chapter as
        // the NAS dresses it, and the place kept in the web reader's words
        let novel = try XCTUnwrap(books.items.first { $0.title == "The Quiet Shore" })
        let epub = try await c.epub(novel.id)
        XCTAssertEqual(epub.chapters.count, epub.sizes.count)
        XCTAssertGreaterThan(epub.chapters.count, 1)
        XCTAssertFalse(epub.toc.isEmpty)
        XCTAssertTrue(epub.chapters[0].hasPrefix("/api/library/epub/\(novel.id)/part/"))
        let chapter = try await c.data(try XCTUnwrap(URL(string: c.base.absoluteString + epub.chapters[0])))
        XCTAssertTrue(String(decoding: chapter, as: UTF8.self).contains("</head>"))
        try await c.reading(novel.id, position: 0.25, place: Reading.words(chapter: 1, part: 0.5))
        var read = try await c.libraryOne("books", id: novel.id)
        var kept = try XCTUnwrap(read.files.first)
        XCTAssertEqual(kept.place, "1:0.5000")
        XCTAssertEqual(kept.position, 0.25, accuracy: 0.0001)
        XCTAssertFalse(kept.done)
        try await c.reading(novel.id, position: 1, place: "2:0.9000")          // the foot of the last chapter
        read = try await c.libraryOne("books", id: novel.id)
        kept = try XCTUnwrap(read.files.first)
        XCTAssertTrue(kept.done)
        try await c.act("/api/library/progress/\(novel.id)", method: "PUT", ["forget": .b(true)])
        // A PDF's pages, and a picture of one
        let guide = try XCTUnwrap(books.items.first { $0.title == "Field Guide to Tides" })
        let leaves = try await c.pdfPages(guide.id)
        XCTAssertGreaterThan(leaves.pages.count, 0)
        let drawn = try await c.data(c.pdfPageURL(guide.id, page: 0, width: 300))
        XCTAssertEqual(UIImage(data: drawn)?.size.width, 300)
        let stats = try await c.stats()
        XCTAssertGreaterThan(stats.totals.n, 0)
        _ = try await c.backups()
        _ = try await c.drives()
        let rot = try await c.integrity()
        XCTAssertGreaterThanOrEqual(rot.files, rot.checked)
        _ = try await c.nasApps()
        let checks = try await c.selfCheck()
        XCTAssertFalse(checks.checks.isEmpty)
        _ = try await c.updates()
        let activity = try await c.activity(limit: 5)
        XCTAssertFalse(activity.rows.isEmpty)

        let name = "Test album \(UUID().uuidString.prefix(6))"
        let pdf = try await c.browse("Bills/Utilities").files[0]
        try await c.newAlbum(name, items: [pdf.id])
        let albums = try await c.photoAlbums()
        let album = try XCTUnwrap(albums.first { $0.name == name })
        XCTAssertEqual(album.files, 1)
        let page = try await c.photoAlbum(album.id)
        XCTAssertEqual(page.items.map(\.id), [pdf.id])
        try await c.deleteAlbum(album.id)

        let file = "trash-test \(UUID().uuidString.prefix(6)).txt"
        let up = try await c.upload(Data("x".utf8), name: file, to: "Empty folder")
        var item: Item?
        for _ in 0..<10 where item == nil {         // the NAS lists it once it has looked at the folder again
            item = try await c.browse("Empty folder").files.first { $0.path == up.path }
            if item == nil { try await Task.sleep(for: .milliseconds(500)) }
        }
        _ = try await c.trash(items: [try XCTUnwrap(item).id])
        let trash = try await c.trashList()
        let entry = try XCTUnwrap(trash.items.first { $0.from == up.path })
        try await c.restore([entry.path])
        var back = false
        for _ in 0..<10 where !back {
            back = try await c.browse("Empty folder").files.contains { $0.name == file }
            if !back { try await Task.sleep(for: .milliseconds(500)) }
        }
        XCTAssertTrue(back)
        await Self.remove(file, from: "Empty folder", on: c)
    }

    /// What the pages laid out after the web app's ask the NAS for the first time: each reply has
    /// to decode, a decision goes through Review's History and back, and a playlist is made,
    /// changed and deleted.
    func testWhatTheNewPagesAskFor() async throws {
        let c = try await client()

        // Review: one folder's worth, as Home's Review card opens it
        let groups = try await c.suggestionGroups()
        let waiting = try await c.suggestions().filter { $0.status == "pending" }
        if let group = groups.groups.first {
            let rows = try await c.suggestions(limit: 500, group: group.key ?? "")
            XCTAssertEqual(rows.filter { $0.status == "pending" }.count, group.n, "\(group)")
        }
        // A decision shows in History, and taking it back puts the suggestion in Review again
        if let one = waiting.first {
            try await c.reject(one.id)
            let rejected = try await c.decisions(status: "rejected")
            let decided = try XCTUnwrap(rejected.rows.first { $0.id == one.id })
            XCTAssertEqual(decided.status, "rejected")
            XCTAssertEqual(decided.fromPath, one.fromPath)
            XCTAssertEqual(decided.itemId, one.itemId)
            XCTAssertNotNil(decided.decidedAt)
            XCTAssertEqual(decided.canUndo, true)
            XCTAssertGreaterThan(rejected.counts["rejected"] ?? 0, 0)
            XCTAssertGreaterThan(rejected.total, 0)
            try await c.undoDecision(one.id)
            let again = try await c.suggestions()
            XCTAssertTrue(again.contains { $0.id == one.id && $0.status == "pending" })
        }
        let every = try await c.decisions()
        XCTAssertEqual(every.total, every.counts.values.reduce(0, +))

        // What changed, by day and by folder, and kept to one kind or one folder
        let changed = try await c.changes(days: 30)
        XCTAssertGreaterThan(changed.total, 0)
        XCTAssertFalse(changed.days.isEmpty)
        XCTAssertFalse(changed.folders.isEmpty)
        XCTAssertFalse(changed.events.isEmpty)
        XCTAssertNotNil(changed.events.first?.at)
        let added = try await c.changes(days: 30, kind: "added")
        XCTAssertFalse(added.events.isEmpty)
        XCTAssertTrue(added.events.allSatisfy { $0.kind == "added" })
        XCTAssertEqual(added.total, changed.total)              // the total counts every kind
        let bills = try await c.changes(days: 30, folder: "Bills")
        XCTAssertTrue(bills.events.allSatisfy { $0.path.hasPrefix("Bills/") || ($0.toPath ?? "").hasPrefix("Bills/") })

        // The log, kept to a kind, to words, and a page further on
        let signIns = try await c.activity(limit: 3, kind: "signin")
        XCTAssertFalse(signIns.rows.isEmpty)
        XCTAssertTrue(signIns.rows.allSatisfy { $0.kind == "signin" })
        XCTAssertNotNil(signIns.failed7D)
        let worded = try await c.activity(limit: 3, q: "Signed in")
        XCTAssertTrue(worded.rows.allSatisfy { $0.detail.localizedCaseInsensitiveContains("signed in") })
        let older = try await c.activity(limit: 3, kind: "signin", offset: 1)
        XCTAssertEqual(older.rows.first?.id, signIns.rows.dropFirst().first?.id)

        // Music: artists, every song, its search, and a playlist from making to deleting
        let artists = try await c.artists()
        XCTAssertTrue(artists.contains { $0.artist == "Mira Vale" && $0.n == 4 && $0.albums == 1 })
        let found = try await c.artists(matching: "mira")
        XCTAssertEqual(found.map(\.artist), ["Mira Vale"])
        let songs = try await c.songs()
        XCTAssertEqual(songs.count, 12)
        let hers = try await c.albums(matching: "", artist: "Mira Vale")
        XCTAssertEqual(hers.albums.count, 1)
        let two = Array(songs.prefix(2).map(\.id))
        let name = "Test list \(UUID().uuidString.prefix(6))"
        let made = try await c.newPlaylist(name, songs: [two[0]])
        addTeardownBlock { try? await c.deletePlaylist(made) }
        let firstTime = try await c.addToPlaylist(made, songs: two)
        XCTAssertEqual(firstTime, 1)                            // the one already on it isn't added twice
        var list = try await c.playlist(made)
        XCTAssertEqual(list.name, name)
        XCTAssertEqual(list.tracks.map(\.id), two)
        try await c.arrangePlaylist(made, songs: two.reversed())
        // A song that isn't sent may be one that somebody else has just put there: only what's said to come off does
        try await c.arrangePlaylist(made, songs: [two[1]])
        try await c.renamePlaylist(made, to: name + " 2")
        list = try await c.playlist(made)
        XCTAssertEqual(list.tracks.map(\.id), two.reversed())
        XCTAssertEqual(list.name, name + " 2")
        try await c.arrangePlaylist(made, songs: [two[1]], without: [two[0]])
        list = try await c.playlist(made)
        XCTAssertEqual(list.tracks.map(\.id), [two[1]])
        let lists = try await c.playlists()
        XCTAssertTrue(lists.contains { $0.id == made })
        try await c.deletePlaylist(made)
        let after = try await c.playlists()
        XCTAssertFalse(after.contains { $0.id == made })

        // A file's own page: the file, and what only that page is told
        let electric = try await c.search(SearchQuery(text: "electric"))
        let bill = try XCTUnwrap(electric.results.first { $0.name.contains("Northwind") })
        let page = try await c.itemPage(bill.id)
        XCTAssertEqual(page.item.id, bill.id)
        XCTAssertEqual(page.item.path, bill.path)
        XCTAssertGreaterThan(page.extras.textLen ?? 0, 0)
        XCTAssertGreaterThanOrEqual(page.extras.versions, 0)

        // Settings: this account's phones, the private links, and the weekly email as it would read
        let phones = try await c.phones()
        XCTAssertTrue(phones.devices.allSatisfy { !$0.name.isEmpty })
        let links = try await c.connections()
        XCTAssertEqual(links.calendarUrl?.hasSuffix(".ics"), true)
        XCTAssertEqual(links.haYaml?.isEmpty, false)
        let weekly = try await c.weeklyEmail()
        XCTAssertFalse(weekly.text.isEmpty)
    }

    /// What the NAS gives an account that isn't the owner's. The app shows each account the pages
    /// the web app would (Page.isOpen), and Home asks only for what it will be given.
    func testWhatOtherAccountsAreGiven() async throws {
        let owner = try await client()
        let tag = Int.random(in: 1000...9999)
        let secret = "Aa1-\(UUID().uuidString)"                 // made up, for two made-up accounts
        try await owner.addAccount(name: "guest-\(tag)", password: secret, role: "editor", folders: ["Documents"])
        try await owner.addAccount(name: "viewer-\(tag)", password: secret, role: "viewer", folders: [])
        let made = try await owner.accounts().filter { $0.name.hasSuffix("-\(tag)") }
        addTeardownBlock {
            for account in made { try? await owner.deleteAccount(account.id) }
            try await Self.forgetHomes(made.map(\.name), on: owner)
        }
        XCTAssertEqual(made.count, 2)

        func refused(_ what: String, _ ask: () async throws -> Void) async {
            do {
                try await ask()
                XCTFail("\(what) answered")
            } catch {
                guard case .notAllowed = error as? APIError else { return XCTFail("\(what): \(error)") }
            }
        }

        // Kept to a folder, though an editor: its files, albums and the library, and nothing else
        let guest = NasbyClient(base: Self.base)
        try await guest.login(password: secret, name: "guest-\(tag)")
        let kept = try await guest.config().me
        XCTAssertTrue(kept.isLimited)
        XCTAssertFalse(kept.may(.organize))
        // With switches everybody has the Trash, for what they may put back
        XCTAssertEqual(Set(Page.allCases.filter { $0.isOpen(to: kept) }).subtracting(kept.hasSwitches ? [.trash] : []),
                       [.files, .library, .albums, .shared, .offline, .settings, .menu])
        if kept.hasSwitches {
            XCTAssertTrue(Page.trash.isOpen(to: kept))
            _ = try await guest.trash()
        }
        _ = try await guest.recent(limit: 3)                    // all Home has to have
        _ = try await guest.browse("")
        _ = try await guest.library()
        _ = try await guest.photoAlbums()
        await refused("Coming up") { _ = try await guest.deadlines() }
        await refused("the sidebar") { _ = try await guest.sidebar() }
        await refused("Review") { _ = try await guest.suggestionGroups() }
        await refused("Photos") { _ = try await guest.nasPhotos() }
        await refused("Music") { _ = try await guest.albums() }
        await guest.logout()

        // A viewer: everything to look at, none of the upkeep
        let viewer = NasbyClient(base: Self.base)
        try await viewer.login(password: secret, name: "viewer-\(tag)")
        let looks = try await viewer.config().me
        XCTAssertFalse(looks.isLimited)
        XCTAssertFalse(looks.may(.organize))
        XCTAssertFalse(Page.review.isOpen(to: looks))
        XCTAssertTrue(Page.due.isOpen(to: looks))
        _ = try await viewer.deadlines()
        _ = try await viewer.sidebar()
        _ = try await viewer.nasPhotos()
        _ = try await viewer.albums()
        await refused("drive health") { _ = try await viewer.drives() }
        await refused("the bit-rot check") { _ = try await viewer.integrity() }
        await refused("Tasks") { _ = try await viewer.tasks() }
        await refused("Activity") { _ = try await viewer.activity() }
        await viewer.logout()
    }

    /// The name somebody is shown by is theirs to change. What they sign in with stays, and what's kept on the iPhone goes by that.
    func testTheNameSomebodyIsShownBy() async throws {
        let owner = try await client()
        guard try await owner.config().me.needsProfile != nil else { throw XCTSkip("This NAS has one name for everything") }
        let name = "guest-\(Int.random(in: 1000...9999))", secret = "Aa1-\(UUID().uuidString)"       // made up, for a made-up account
        addTeardownBlock {
            for account in try await owner.accounts() where account.name == name { try await owner.deleteAccount(account.id) }
            try await Self.forgetHomes([name], on: owner)
        }
        try await owner.act("/api/accounts", ["name": .s(name), "password": .s(secret), "level": "viewer", "everything": true])
        let guest = NasbyClient(base: Self.base)
        try await guest.login(password: secret, name: name)
        let before = try await guest.config().me
        XCTAssertEqual(before.needsProfile, false, "It's asked of the owner alone")
        let now = try await guest.change(myName: "Mira Lind")
        XCTAssertEqual(now.name, "Mira Lind")
        XCTAssertEqual(now.login, name)
        XCTAssertEqual(now.key, before.key)
        let heard = try await guest.config().me
        XCTAssertEqual(heard, now)
        do {
            _ = try await guest.change(me: Profile(name: "Mira Lind", login: "mira", email: ""))
            XCTFail("Only whoever runs Nasby changes what somebody signs in with")
        } catch APIError.notAllowed {}
        await guest.logout()
    }

    /// One's own account, for somebody who isn't the owner: who they are, where they're signed in, and a new password that leaves this iPhone in.
    /// On a NAS with switches only, as the next one.
    func testOnesOwnAccount() async throws {
        let owner = try await client()
        guard try await owner.config().me.hasSwitches else { throw XCTSkip("This NAS has no switches") }
        // Made up, for a made-up account
        let name = "guest-\(Int.random(in: 1000...9999))", secret = "Aa1-\(UUID().uuidString)", next = "Bb2-\(UUID().uuidString)"
        addTeardownBlock {
            for account in try await owner.accounts() where account.name == name { try await owner.deleteAccount(account.id) }
            try await Self.forgetHomes([name], on: owner)
        }
        try await owner.act("/api/accounts", ["name": .s(name), "password": .s(secret), "level": "contributor", "folders": .strings(["Photos"])])
        func signedIn(with password: String) async throws -> NasbyClient {
            let c = NasbyClient(base: Self.base)
            try await c.login(password: password, name: name)
            return c
        }
        func isOut(_ c: NasbyClient) async throws -> Bool {
            do { _ = try await c.me(); return false } catch APIError.notSignedIn { return true }
        }

        let phone = try await signedIn(with: secret), laptop = try await signedIn(with: secret), tablet = try await signedIn(with: secret)
        let me = try await phone.me(), known = try await phone.config().me
        XCTAssertEqual(me, known, "The two say the same of somebody")
        XCTAssertEqual(AccountWords.may(me).can, "You can open and search Photos. There you can also add files and use Ask.")
        XCTAssertEqual(MyAccountPage.signsIn(me), "Signs in as \(name)")

        let rows = try await phone.mySessions()
        XCTAssertEqual(rows.count, 3, "Nobody else's")
        XCTAssertEqual(rows.filter(\.current).count, 1)
        XCTAssertTrue(rows.allSatisfy { $0.agent?.isEmpty == false && $0.created != nil && $0.lastSeen != nil }, "\(rows)")
        let ownRow = try XCTUnwrap(rows.first(where: \.current)), other = try XCTUnwrap(rows.first { !$0.current })
        for (id, ended) in [(other.id, 1), (other.id, 0), (ownRow.id, 0), ("others", 1), ("others", 0)] {
            let n = try await phone.endMySession(id)
            XCTAssertEqual(n, ended, id)
        }
        let left = try await phone.mySessions().map(\.id), others = [try await isOut(laptop), try await isOut(tablet)]
        XCTAssertEqual(left, [ownRow.id])
        XCTAssertEqual(others, [true, true])

        let browser = try await signedIn(with: secret)
        do {
            try await phone.changeMyPassword(current: next, new: next)
            XCTFail("That isn't the password")
        } catch APIError.notAllowed(let why) { XCTAssertEqual(why, "Your current password isn't right") }
        try await phone.changeMyPassword(current: secret, new: next)
        let nowIn = [try await isOut(phone), try await isOut(browser)]
        XCTAssertEqual(nowIn, [false, true])
        let again = try await signedIn(with: next), sameKey = try await again.me().key
        XCTAssertEqual(sameKey, me.key)
        do {
            _ = try await phone.twoStepStart(password: next, for: me)
            XCTFail("Two-step sign-in is for whoever runs Nasby")
        } catch APIError.notAllowed {}
        for c in [again, phone] { await c.logout() }
    }

    /// Somebody's account as the owner's app makes it, changes it and takes it away again, with what it sends for that. On a NAS with switches only.
    func testSomebodyElsesAccount() async throws {
        let owner = try await client()
        guard try await owner.config().me.hasSwitches else { throw XCTSkip("This NAS has no switches") }
        let tag = Int.random(in: 1000...9999), name = "helper-\(tag)", later = "assistant-\(tag)", secret = "Aa1-\(UUID().uuidString)", next = "Bb2-\(UUID().uuidString)"
        addTeardownBlock {
            for account in try await owner.accounts() where [name, later].contains(account.name) { try await owner.deleteAccount(account.id) }
            try await Self.forgetHomes([name, later], on: owner)
        }
        func listed(_ id: Int) async throws -> Account? { try await owner.accounts().first { $0.id == id } }
        func isOut(_ c: NasbyClient) async throws -> Bool {
            do { _ = try await c.me(); return false } catch APIError.notSignedIn { return true }
        }

        var draft = AccountDraft(nil)
        (draft.display, draft.password, draft.everything) = ("Tax helper", secret, false)
        draft.name = name
        draft.add("Documents")
        draft.choose(.viewer)
        draft.lastDay = "2099-01-31"
        XCTAssertNil(draft.trouble(isNew: true))
        let made = try await owner.addAccount(draft.body(isNew: true)), listedNow = try await listed(made.id), first = try XCTUnwrap(listedNow)
        for account in [made, first] {
            XCTAssertEqual([account.name, account.shownName, account.level, account.endsOn], [name, "Tax helper", "viewer", "2099-01-31"])
            XCTAssertEqual(account.folders, ["Documents"]); XCTAssertEqual(account.rights, ["ask"])
            XCTAssertEqual([account.ended, account.disabled, account.twofa], [false, false, false]); XCTAssertNil(account.lastLogin)
        }
        // Saved as it is, nothing about it is another
        try await owner.editAccount(made.id, AccountDraft(first).body(isNew: false))
        var now = try await listed(made.id)
        XCTAssertEqual(now, first)

        let phone = NasbyClient(base: Self.base), laptop = NasbyClient(base: Self.base)
        for c in [phone, laptop] { try await c.login(password: secret, name: name) }
        let rows = try await owner.accountSessions(made.id)
        XCTAssertEqual(rows.count, 2); XCTAssertTrue(rows.allSatisfy { $0.agent?.isEmpty == false && !$0.current })
        var ended = try await owner.signOutAccount(made.id)
        XCTAssertEqual(ended, 2)
        ended = try await owner.signOutAccount(made.id)
        XCTAssertEqual(ended, 0)
        for c in [phone, laptop] { let out = try await isOut(c); XCTAssertTrue(out) }

        // What they can do and see, and no end any more
        now = try await listed(made.id)
        draft = AccountDraft(now)
        draft.choose(.contributor)
        draft.rights.insert(.delete)
        draft.add("Photos")
        draft.lastDay = nil
        try await owner.editAccount(made.id, draft.body(isNew: false))
        now = try await listed(made.id)
        XCTAssertEqual(now?.level, "contributor"); XCTAssertEqual(now?.rights, ["add", "delete", "ask"]); XCTAssertEqual(now?.folders, ["Documents", "Photos"]); XCTAssertNil(now?.endsOn)
        XCTAssertFalse(draft.isChanged(from: AccountDraft(now)), "The page has nothing left to save")
        // An Admin sees everything, and is kept to nothing
        draft.choose(.admin)
        try await owner.editAccount(made.id, draft.body(isNew: false))
        now = try await listed(made.id)
        XCTAssertEqual(now?.level, "admin"); XCTAssertEqual(now?.folders, [])
        draft.choose(.viewer)
        XCTAssertEqual(draft.folders, ["Documents", "Photos"])
        try await owner.editAccount(made.id, draft.body(isNew: false))

        // By itself: the names, a password, what's always done with sensitive photos, two-step sign-in, off and on
        try await owner.editAccount(made.id, AccountDraft.names(Profile(name: "Assistant", login: later)))
        try await owner.editAccount(made.id, ["password": .s(next)])
        for (value, fixed) in [(.text("hide"), "hide"), (.nothing, nil)] as [(PrefValue, String?)] {
            let reply = try await owner.fix(options: ["photos.sensitive": value], for: made.id)
            XCTAssertEqual(reply.locked?["photos.sensitive"]?.text, fixed)
        }
        try await owner.editAccount(made.id, ["twofa": false])
        try await phone.login(password: next, name: later)
        try await owner.editAccount(made.id, ["disabled": true])
        let isOff = try await isOut(phone)
        XCTAssertTrue(isOff)
        now = try await listed(made.id)
        XCTAssertEqual([now?.name, now?.shownName, now?.level], [later, "Assistant", "viewer"]); XCTAssertEqual(now?.disabled, true); XCTAssertEqual(now?.folders, ["Documents", "Photos"])
        try await owner.editAccount(made.id, ["disabled": false])

        try await owner.deleteAccount(made.id)
        now = try await listed(made.id)
        XCTAssertNil(now)
    }

    /// An Admin's two-step sign-in, from the key to the recovery codes, others in their place, and off again. The owner's own stays as it is.
    func testAnAdminsTwoStepSignIn() async throws {
        let owner = try await client()
        let owners = try await owner.config().me
        guard owners.hasSwitches else { throw XCTSkip("This NAS has no switches") }
        let name = "admin-\(Int.random(in: 1000...9999))", secret = "Aa1-\(UUID().uuidString)"      // made up, for a made-up account
        addTeardownBlock {
            for account in try await owner.accounts() where account.name == name { try await owner.deleteAccount(account.id) }
            try await Self.forgetHomes([name], on: owner)
        }
        try await owner.act("/api/accounts", ["name": .s(name), "password": .s(secret), "level": "admin", "everything": true])
        let admin = NasbyClient(base: Self.base)
        try await admin.login(password: secret, name: name)
        let me = try await admin.me()
        XCTAssertEqual(me.twofa, false)

        do {
            _ = try await admin.twoStepNewCodes(password: secret, for: me)
            XCTFail("There are none to replace")
        } catch { XCTAssertEqual(error.localizedDescription, "Two-step sign-in is off") }
        let setup = try await admin.twoStepStart(password: secret, for: me)
        var isOn = try await admin.twoStepIsOn(for: me)
        XCTAssertFalse(isOn, "Not before the code")
        let codes = try await admin.twoStepConfirm(code: Self.code(for: setup.secret), for: me).recoveryCodes
        XCTAssertGreaterThan(codes.count, 1)
        isOn = try await admin.twoStepIsOn(for: me)
        XCTAssertTrue(isOn)
        let more = try await admin.twoStepNewCodes(password: secret, for: me).recoveryCodes
        XCTAssertTrue(Set(more).isDisjoint(with: codes))

        let next = NasbyClient(base: Self.base)
        do {
            try await next.login(password: secret, name: name)
            XCTFail("It asks for the code")
        } catch APIError.needsCode {}
        try await next.login(password: secret, name: name, code: more.first)
        await next.logout()
        try await admin.twoStepOff(password: secret, for: me)
        isOn = try await admin.twoStepIsOn(for: me)
        XCTAssertFalse(isOn)
        let after = try await owner.me()
        XCTAssertEqual(after, owners, "It's their own")
        await admin.logout()
    }

    /// What an authenticator shows for this key right now.
    private static func code(for key: String) -> String {
        let letters = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
        let bits = key.compactMap { letters.firstIndex(of: $0) }.flatMap { n in (0..<5).reversed().map { n >> $0 & 1 } }
        let secret = stride(from: 0, through: bits.count - 8, by: 8).map { at in UInt8(bits[at..<at + 8].reduce(0) { $0 << 1 | $1 }) }
        let half = withUnsafeBytes(of: UInt64(Date.now.timeIntervalSince1970 / 30).bigEndian) { Data($0) }
        let made = Array(HMAC<Insecure.SHA1>.authenticationCode(for: half, using: SymmetricKey(data: secret))), from = Int(made[19] & 15)
        return String(format: "%06d", (made[from..<from + 4].reduce(0) { $0 << 8 | Int($1) } & 0x7fff_ffff) % 1_000_000)
    }

    /// An Admin's pages ask for nothing that the NAS keeps for its owner (rights.py), and what they leave out is what
    /// it refuses. On a NAS with switches only.
    func testAnAdminsPagesGetWhatTheyAskFor() async throws {
        let owner = try await client()
        guard try await owner.config().me.hasSwitches else { throw XCTSkip("This NAS has no switches") }
        let tag = Int.random(in: 1000...9999), secret = "Aa1-\(UUID().uuidString)"      // made up, for two made-up accounts
        let name = "admin-\(tag)", other = "viewer-\(tag)"
        for (who, level) in [(name, "admin"), (other, "viewer")] {
            // Before there is one, so that it goes whatever fails after that. One that's left on the NAS is a failure too
            addTeardownBlock {
                for account in try await owner.accounts() where account.name == who { try await owner.deleteAccount(account.id) }
            }
            try await owner.act("/api/accounts", ["name": .s(who), "password": .s(secret), "level": .s(level), "everything": .b(true)])
        }
        let made = try await owner.accounts()
        XCTAssertEqual(made.first { $0.name == name }?.level, "admin")
        let viewer = try XCTUnwrap(made.first { $0.name == other })

        let admin = NasbyClient(base: Self.base)
        try await admin.login(password: secret, name: name)
        let me = try await admin.config().me
        XCTAssertTrue(me.runsIt); XCTAssertFalse(me.owner)
        XCTAssertEqual(Set(Page.allCases.filter { $0.isOpen(to: me) }), Set(Page.allCases))

        // What the settings pages load, and every setting on them has a value to show
        let values = try await admin.nasSettings().values
        let parts = await MainActor.run { SettingGroup.shown(to: me).flatMap(\.parts) + [SettingPart.alerts.shown(to: me), SettingPart.homes.shown(to: me)].compactMap(\.self) }
        for field in parts.flatMap(\.blocks).flatMap(\.fields) { XCTAssertNotNil(values[field.key], field.key) }
        XCTAssertNotNil(values["offsite_kind"], "“Your files off-site” goes by it")
        _ = try await admin.connections()
        _ = try await admin.versionsRoom()
        _ = try await admin.weeklyEmail()
        _ = try await admin.updates()
        _ = try await admin.addons()
        _ = try await admin.accounts()
        let theirs = try await admin.options(of: viewer.id)
        XCTAssertEqual(theirs.name, other)
        _ = try await admin.shares()
        _ = try await admin.uploadLinks()
        _ = try await admin.phones()
        _ = try await admin.state(of: .meaning)
        _ = try await admin.pictureChip()
        _ = try await admin.filesOffsite()
        _ = try await admin.volumesLayout()
        _ = try await admin.cloudDrives()
        _ = try await admin.settingsFile()
        // The other pages for whoever runs it, and Home's cards
        _ = try await admin.activity()
        _ = try await admin.tasks()
        _ = try await admin.drives()
        _ = try await admin.integrity()
        _ = try await admin.selfCheck()
        _ = try await admin.backups()
        _ = try await admin.analytics()
        _ = try await admin.automations()
        _ = try await admin.cleanupPlan()
        _ = try await admin.recycleBin()
        _ = try await admin.holdOnChanges()
        _ = try await admin.trash()
        _ = try await admin.appsInFull()
        let _: ImportView.Answer = try await admin.get("/api/import")

        func refused(_ what: String, _ ask: () async throws -> Void) async {
            do {
                try await ask()
                XCTFail("\(what) answered")
            } catch {
                guard case .notAllowed = error as? APIError else { return XCTFail("\(what): \(error)") }
            }
        }
        await refused("Security") { _ = try await admin.security() }
        await refused("the move") { _ = try await admin.moveState() }
        await refused("locked folders") { _ = try await admin.lockedFolders() }
        await refused("a mail setting") { _ = try await admin.save(settings: ["mail_host": .s("mail.example.com")]) }
        await admin.logout()
    }

    /// The way of two photos to the NAS: what the photo backup asks it for each (PhotoBackup.start), in that order, and what "Compare with
    /// the NAS again" asks after that.
    private func backUp(to folder: String, by them: NasbyClient, as me: Me, _ line: UInt = #line) async throws {
        let month = PhotoBackup.month(of: .now, in: folder), photo = Data("made up for \(folder)".utf8), size = Int64(photo.count)
        let session = URLSession(configuration: NasbyClient.configuration())
        func isThere(_ name: String, hasSent: Bool) async throws -> Bool {
            let listing = try await PhotoBackup.listing(of: month, in: folder, hasSent: hasSent, on: them)
            return try await PhotoBackup.isThere(PhotoBackup.alike(listing, name, size), on: them)
        }
        XCTAssertTrue(me.may(.add, at: [folder]), folder, line: line)
        for name in ["IMG_0001.HEIC", "IMG_0002.HEIC"] {
            let hasSent = name != "IMG_0001.HEIC"
            if hasSent {
                let trouble = await PhotoBackup.trouble(with: folder, for: me, on: them)
                XCTAssertNil(trouble, folder, line: line)
            }
            var there = try await isThere(name, hasSent: hasSent)
            XCTAssertFalse(there, folder, line: line)
            try await them.ensureFolder(month)
            let (said, reply) = try await session.upload(for: them.uploadRequest(name: name, to: month), from: photo)
            XCTAssertEqual(BackupWire.outcome(reply as? HTTPURLResponse, said, nil), .sent(size), folder, line: line)
            for _ in 0..<30 where !there {
                try await Task.sleep(for: .seconds(1))
                there = try await isThere(name, hasSent: true)
            }
            XCTAssertTrue(there, folder, line: line)
        }
        let unlisted = try await PhotoBackup.unlisted([month], on: them)
        XCTAssertNil(unlisted, folder, line: line)
    }

    func testPhotosMakeTheFoldersTheyGoTo() async throws {
        let owner = try await client(), tag = String(UUID().uuidString.prefix(8)), folder = "Empty folder/Phone \(tag)"
        addTeardownBlock {
            _ = try await owner.trash(folders: [folder])
            await Self.forget(tag, on: owner)
        }
        try await backUp(to: folder, by: owner, as: try await owner.config().me)
    }

    /// Into every folder that's somebody's to add to, also by those who are kept to some folders: the NAS lets them at nothing above those.
    /// What the share sheet sends goes there as well.
    func testPhotosOfSomebodyWhoIsKeptToSomeFolders() async throws {
        let owner = try await client()
        guard try await owner.config().me.hasSwitches else { throw XCTSkip("This NAS has no switches") }
        let tag = "photos\(Int.random(in: 100_000...999_999))", secret = "Aa1-\(UUID().uuidString)"      // made up, for made-up accounts
        let house = "House \(tag)", below = "Empty folder/Kept \(tag)"
        addTeardownBlock {
            for account in try await owner.accounts() where account.name.hasSuffix(tag) { try await owner.deleteAccount(account.id) }
            // The private folders are nobody's by now
            let homes = try await owner.browse("Users").folders.map(\.name).filter { $0.contains(tag) }
            _ = try await owner.trash(folders: [house, below] + homes.map { "Users/\($0)" })
            await Self.forget(tag, on: owner)
        }
        for (above, name) in [("", house), ("Empty folder", "Kept \(tag)")] { try await owner.newFolder(in: above, name: name) }
        for (kind, level, rights, kept) in [("adds", "contributor", ["add", "ask"], house), ("below", "contributor", ["add", "ask"], below),
                                            ("looks", "viewer", ["ask"], house)] {
            let name = "\(kind)-\(tag)"
            try await owner.act("/api/accounts", ["name": .s(name), "password": .s(secret), "level": .s(level), "rights": .strings(rights),
                                                  "folders": .strings([kept]), "everything": false])
            let them = NasbyClient(base: Self.base)
            try await them.login(password: secret, name: name)
            let me = try await them.config().me, home = try XCTUnwrap(me.home)
            XCTAssertTrue(me.isLimited)
            for folder in [home, "\(home)/Phone"] + (kind == "looks" ? [] : [kept, "\(kept)/Phone"]) { try await backUp(to: folder, by: them, as: me) }
            let key = try await them.makeDeviceKey(name: "Test iPhone")
            XCTAssertTrue(me.may(.add, at: [key.folder]), "\(kind): \(key.folder)")
            let sent = try await NasbyClient(base: Self.base).send(Data("from the share sheet".utf8), name: "shared \(tag).txt", key: key.key)
            XCTAssertTrue(sent.ok, kind)
            try await them.removeDeviceKey(key.id)
            await them.logout()
        }
    }

    /// Somebody who is kept to these folders, signed in. When the test is over the account is gone again, and so are the folders with the
    /// tag in their names: those in `made`, and its private one.
    private func somebody(keptTo folders: [String], _ rights: [String], tag: String, made: [String] = [], by owner: NasbyClient) async throws -> NasbyClient {
        let name = "kept-\(tag)", secret = "Aa1-\(UUID().uuidString)"             // made up, for a made-up account
        addTeardownBlock {
            for account in try await owner.accounts() where account.name.hasSuffix(tag) { try await owner.deleteAccount(account.id) }
            let homes = try await owner.browse("Users").folders.map(\.name).filter { $0.contains(tag) }
            _ = try await owner.trash(folders: made + homes.map { "Users/\($0)" })
            await Self.forget(tag, on: owner)
        }
        try await owner.act("/api/accounts", ["name": .s(name), "password": .s(secret), "level": "viewer", "rights": .strings(rights),
                                              "folders": .strings(folders), "everything": false])
        let them = NasbyClient(base: Self.base)
        try await them.login(password: secret, name: name)
        return them
    }

    /// Where somebody who is kept to some folders finds one by its name: in those at the top the NAS lists what's inside too, and each of
    /// their own is there however deep it lies.
    func testTheFoldersThatSomebodyKeptToSomeCanFind() async throws {
        let owner = try await client()
        guard try await owner.config().me.hasSwitches else { throw XCTSkip("This NAS has no switches") }
        let tag = "find\(Int.random(in: 100_000...999_999))", house = "House \(tag)", below = "Empty folder/Kept \(tag)"
        for path in [house, "\(house)/Homework", "\(house)/Homework/Math", below] {
            try await owner.newFolder(in: Upkeep.folder(path), name: Upkeep.name(path))
        }
        let them = try await somebody(keptTo: [house, below], ["add", "organize"], tag: tag, made: [house, below], by: owner)
        let me = try await them.config().me
        XCTAssertTrue(me.isLimited)
        let all = try await them.folders(for: me, deep: 4)
        XCTAssertEqual(Set(all.prefix(3)), [house, below, "Users/kept-\(tag)"])
        XCTAssertEqual(all.dropFirst(3), ["\(house)/Homework", "\(house)/Homework/Math"])
        await them.logout()
    }

    /// A PDF among the books, for somebody who is kept to the folder it's in: the NAS draws its pages for the reader, and keeps their place in it.
    func testAPdfIsReadBySomebodyKeptToItsFolder() async throws {
        let owner = try await client()
        guard try await owner.config().me.hasSwitches else { throw XCTSkip("This NAS has no switches") }
        let them = try await somebody(keptTo: ["Books"], [], tag: "reads\(Int.random(in: 100_000...999_999))", by: owner)
        let me = try await them.config().me, books = try await them.libraryList("books")
        let guide = try XCTUnwrap(books.items.first { $0.title == "Field Guide to Tides" })
        var book = try await them.libraryOne("books", id: guide.id)
        let file = try XCTUnwrap(book.files.first)
        XCTAssertTrue(me.isLimited && LibraryOneView.reads(file, for: me))
        let pages = try await them.pdfPages(file.id), drawn = try await them.data(them.pdfPageURL(file.id, page: 0, width: 300))
        XCTAssertGreaterThan(pages.pages.count, 0)
        XCTAssertEqual(UIImage(data: drawn)?.size.width, 300)
        try await them.reading(file.id, position: 0.5, place: "0")
        book = try await them.libraryOne("books", id: guide.id)
        XCTAssertEqual(try XCTUnwrap(book.files.first).position, 0.5, accuracy: 0.0001)
        await them.logout()
    }

    /// What Apple's Files app offers an account (Me.filesPowers), and what the NAS then does: whatever is offered works. What isn't
    /// is turned down, but for the moves in `less`, which the NAS would do. On a NAS with switches only.
    func testFilesOffersWhatTheNASThenDoes() async throws {
        let owner = try await client()
        guard try await owner.config().me.hasSwitches else { throw XCTSkip("This NAS has no switches") }
        let tag = "files\(Int.random(in: 100_000...999_999))", secret = "Aa1-\(UUID().uuidString)"      // made up, for made-up accounts
        addTeardownBlock {
            for account in try await owner.accounts() where account.name.hasSuffix(tag) { try await owner.deleteAccount(account.id) }
            for place in ["Empty folder", "Users"] {            // the private folders are nobody's by now
                let left = try await owner.browse(place).folders.map(\.name).filter { $0.contains(tag) }
                _ = try await owner.trash(folders: left.map { "\(place)/\($0)" })
            }
            await Self.forget(tag, on: owner)
        }
        func does(_ work: () async throws -> Void) async throws -> Bool {
            do {
                try await work()
                return true
            } catch let no as APIError {
                if case .notFound = no { return false }         // to this account it isn't there
                guard no.isRefusal else { throw no }
                return false
            }
        }

        let kept = try await owner.newFolder(in: "Empty folder", name: "Kept \(tag)").path, given = try await owner.newFolder(in: "Empty folder", name: "Given \(tag)").path
        let accounts: [(kind: String, level: String, rights: [String])] = [
            ("looks", "viewer", ["ask"]), ("adds", "contributor", ["add", "ask"]), ("orders", "viewer", ["organize"]), ("clears", "viewer", ["delete"]),
            ("runs", "admin", []), ("kept", "viewer", ["add", "organize", "delete"])]
        let somebodys = "Users/looks-\(tag)", fromSomebody = "\(somebodys)/For kept"
        // Files has one power for taking files, whether they're new or come from another folder. So one that adds and moves nothing
        // isn't offered moving in its private folder either, or it could move its files to where the NAS won't have them; and one
        // that moves and adds nothing finds no folder outside its private one that takes them
        let less: Set = ["adds: private to private", "orders: shared to shared", "orders: private to shared"]
        for (kind, level, rights) in accounts {
            let name = "\(kind)-\(tag)", folders = kind == "kept" ? [kept] : []
            var asked: J = ["name": .s(name), "password": .s(secret), "level": .s(level), "folders": .strings(folders), "everything": .b(folders.isEmpty)]
            if level != "admin", case .o(var all) = asked { all["rights"] = .strings(rights); asked = .o(all) }
            try await owner.act("/api/accounts", asked)
            let them = NasbyClient(base: Self.base)
            try await them.login(password: secret, name: name)
            let me = try await them.config().me, home = try XCTUnwrap(me.home)
            XCTAssertEqual(home, "Users/\(name)")
            var places = [kept, home]
            if kind == "kept" {
                try await owner.newFolder(in: somebodys, name: "For kept")
                let ids = try await owner.accounts().filter { $0.name == name }.map(\.id)
                for path in [given, fromSomebody] { try await owner.act("/api/shared/folders", ["path": .s(path), "users": .ints(ids)]) }
                places += [given, fromSomebody]
            }

            /// A file goes from one folder to another, if the NAS will have it so. In Files that takes a file that may be moved and a
            /// folder that takes files.
            func moves(_ file: Item, to folder: String, _ locked: Bool?, _ what: String) async throws {
                let isOffered = me.filesPowers(file: file.path).contains(.allowsReparenting)
                    && me.filesPowers(folder: folder, locked: locked, shared: shared).contains(.allowsAddingSubItems)
                let done = try await does { try await them.move(items: [file.id], to: folder).checked() }
                XCTAssertEqual(isOffered, done && !less.contains("\(kind): \(what)"), "\(kind): \(what)")
                if less.contains("\(kind): \(what)") { XCTAssertTrue(done, "the NAS turns it down as well by now: \(kind): \(what)") }
            }
            func listed(_ name: String, in folder: String) async throws -> BrowseResult {
                var list = try await them.browse(folder)
                for _ in 0..<30 where !list.files.contains(where: { $0.name == name }) {
                    try await Task.sleep(for: .seconds(1))
                    list = try await them.browse(folder)
                }
                return list
            }
            let shared = await FoldersShared().paths(by: them)
            XCTAssertEqual(Set(shared), kind == "kept" ? [given, fromSomebody] : [])

            // At the top, and the folder that everybody's are in
            for top in try await them.browse("").folders where ["Empty folder", "Users"].contains(top.name) {
                let adds = try await does { try await them.newFolder(in: top.name, name: "Top \(kind) \(tag)") }
                XCTAssertEqual(me.filesPowers(folder: top.name, locked: top.locked).contains(.allowsAddingSubItems), adds, "\(kind), \(top.name)")
                XCTAssertEqual(adds, kind == "runs" || (kind == "adds" && top.name == "Empty folder"))
            }
            for place in places {
                let what = "\(kind) in \(place)"
                for one in ["One", "Two"] { try await owner.newFolder(in: place, name: "\(one) \(kind) \(tag)") }
                try await owner.upload(Data("made up".utf8), name: "a \(kind) \(tag).txt", to: place)
                let list = try await listed("a \(kind) \(tag).txt", in: place), which = place == home ? "private" : "shared"
                let file = try XCTUnwrap(list.files.first { $0.name == "a \(kind) \(tag).txt" }, what), ofFile = me.filesPowers(file: file.path)
                let two = try ["One", "Two"].map { one in try XCTUnwrap(list.folders.first { $0.name == "\(one) \(kind) \(tag)" }, what) }
                let one = "\(place)/\(two[0].name)", other = "\(place)/\(two[1].name)", ofFolder = me.filesPowers(folder: one, locked: two[0].locked)
                XCTAssertEqual(ofFolder, me.filesPowers(folder: other, locked: two[1].locked))
                var done = try await does { try await them.newFolder(in: one, name: "New") }
                XCTAssertEqual(ofFolder.contains(.allowsAddingSubItems), done, "adding: \(what)")
                done = try await does { try await them.rename(item: file.id, to: "b \(kind) \(tag).txt") }
                XCTAssertEqual(ofFile.contains(.allowsRenaming), done, "a file's name: \(what)")
                try await moves(file, to: one, two[0].locked, place == fromSomebody ? "somebody's to somebody's" : "\(which) to \(which)")
                done = try await does { try await them.trash(items: [file.id]).checked() }
                XCTAssertEqual(ofFile.contains(.allowsDeleting), done, "deleting a file: \(what)")
                done = try await does { try await them.rename(folder: one, to: "Named \(kind) \(tag)") }
                XCTAssertEqual(ofFolder.contains(.allowsRenaming), done, "a folder's name: \(what)")
                done = try await does { try await them.trash(folders: [other]).checked() }
                XCTAssertEqual(ofFolder.contains(.allowsDeleting), done, "deleting a folder: \(what)")
            }

            // Out of the private folder, and back in. By the powers this is one thing, and by the NAS's rules it's two places
            for (from, to, what) in [(home, kept, "private to shared"), (kept, home, "shared to private")] {
                let name = "\(what) \(kind) \(tag).txt", above = (to as NSString).deletingLastPathComponent
                try await owner.upload(Data("made up".utf8), name: name, to: from)
                let list = try await listed(name, in: from), beside = try await them.browse(above)
                let file = try XCTUnwrap(list.files.first { $0.name == name }, "\(kind): \(what)")
                let target = try XCTUnwrap(beside.folders.first { "\(above)/\($0.name)" == to }, "\(kind): \(what)")
                try await moves(file, to: to, target.locked, what)
            }

            // The private folder itself. And another's, for an Admin, who can put it in the Trash
            let ofHome = me.filesPowers(folder: home, locked: nil)
            var done = try await does { try await them.rename(folder: home, to: "Mine \(tag)") }
            XCTAssertFalse(done || ofHome.contains(.allowsRenaming), kind)
            done = try await does { try await them.trash(folders: [home]).checked() }
            XCTAssertFalse(done || ofHome.contains(.allowsDeleting), kind)
            if kind == "runs" {
                done = try await does { try await them.rename(folder: somebodys, to: "Named \(tag)") }
                XCTAssertFalse(done || me.filesPowers(folder: somebodys, locked: false).contains(.allowsRenaming))
            }
            // The folder it's kept to: called something else it wouldn't be the account's any more. What was shared with it is listed
            // there as if it were on the way down, and by what the NAS says when it's asked it's no other than its own
            if kind == "kept" {
                let whole: NSFileProviderItemCapabilities = [.allowsContentEnumerating, .allowsAddingSubItems, .allowsDeleting]
                for (path, isOwn, powers) in [(given, false, whole), (fromSomebody, false, .allowsContentEnumerating), (kept, true, whole)] {
                    let above = (path as NSString).deletingLastPathComponent
                    let beside = try await them.browse(above), folder = try XCTUnwrap(beside.folders.first { "\(above)/\($0.name)" == path }, path)
                    XCTAssertNil(folder.locked)
                    XCTAssertEqual(me.isUnsure(of: path, locked: folder.locked), !isOwn)
                    let its = me.filesPowers(folder: path, locked: folder.locked, shared: shared)
                    XCTAssertEqual(its, powers, path)
                    done = try await does { try await them.newFolder(in: path, name: "In it \(tag)") }
                    XCTAssertEqual(its.contains(.allowsAddingSubItems), done, path)
                    done = try await does { try await them.rename(folder: path, to: "Named \(kind) \(tag)") }
                    XCTAssertFalse(done, path)
                    XCTAssertTrue(me.keepsItsName(locked: folder.locked), path)
                    done = try await does { try await them.trash(folders: [path]).checked() }
                    XCTAssertEqual(its.contains(.allowsDeleting), done, path)
                }
            }
            await them.logout()
        }
    }
}
