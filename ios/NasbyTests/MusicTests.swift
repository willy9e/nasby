import XCTest
@testable import Nasby

/// What Music says and how it's measured out. No server needed, and nothing is played.
final class MusicTests: XCTestCase {
    func testASongThatWontPlaySaysWhoseFaultItIs() {
        // A NAS that isn't there: the song is fine, and Play may work the next time
        for code in [URLError.Code.cannotConnectToHost, .networkConnectionLost, .notConnectedToInternet, .timedOut, .cannotFindHost] {
            XCTAssertEqual(MusicPlayer.words(for: URLError(code)), "Your Nasby isn't answering.")
        }
        // As the player hands it over
        XCTAssertEqual(MusicPlayer.words(for: NSError(domain: NSURLErrorDomain, code: NSURLErrorCannotConnectToHost)), "Your Nasby isn't answering.")
        // A kind of file this iPhone doesn't know, with iOS's own reason
        let kind = NSError(domain: "AVFoundationErrorDomain", code: -11828, userInfo: [NSLocalizedDescriptionKey: "Cannot Open"])
        XCTAssertEqual(MusicPlayer.words(for: kind), "This \(ThisDevice.name) can't play this file. (Cannot Open)")
        XCTAssertEqual(MusicPlayer.words(for: nil), "This \(ThisDevice.name) can't play this file.")
    }

    func testHowManySongsAnAlbumHas() {
        // Before the songs are here, and once they are: they know better than the list did
        XCTAssertEqual(MusicWords.songs(nil, of: 12, most: 2000), "12 songs")
        XCTAssertEqual(MusicWords.songs(11, of: 12, most: 2000), "11 songs")
        XCTAssertEqual(MusicWords.songs(1, of: 0, most: 2000), "1 song")
        // More than the NAS gives at once: how many there are, and how many of them these are
        XCTAssertEqual(MusicWords.songs(2000, of: 3210, most: 2000), "\(3210.formatted()) songs (first \(2000.formatted()))")
        XCTAssertEqual(MusicWords.songs(2000, of: 2000, most: 2000), "\(2000.formatted()) songs")
    }

    /// A NAS with one playlist. It takes off every song it isn't sent, and puts none on, as Nasby does.
    private final class OnePlaylist: URLProtocol {
        static let songs = Locked<[Int]>([])
        /// The songs it was last sent.
        static let sent = Locked<[Int]>([])
        /// It says no to the next change.
        static let refuses = Locked(false)

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            var status = 200
            if request.httpMethod == "PUT" {
                var body = request.httpBody ?? Data()
                if let stream = request.httpBodyStream {
                    stream.open()
                    defer { stream.close() }
                    var some = [UInt8](repeating: 0, count: 4096)
                    while case let n = stream.read(&some, maxLength: some.count), n > 0 { body.append(contentsOf: some[..<n]) }
                }
                Self.sent.value = (try? JSONDecoder().decode([String: [Int]].self, from: body))?["ids"] ?? []
                if Self.refuses.value { status = 500 } else { Self.songs.value = Self.sent.value.filter(Self.songs.value.contains) }
                Self.refuses.value = false
            }
            let tracks = Self.songs.value.map { #"{"id": \#($0), "path": "Music/\#($0).mp3", "name": "\#($0).mp3"}"# }.joined(separator: ", ")
            guard let http = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(#"{"id": 7, "name": "Road", "tracks": [\#(tracks)]}"#.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(playlist songs: [Int]) -> NasbyClient {
        (OnePlaylist.songs.value, OnePlaylist.refuses.value) = (songs, false)
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [OnePlaylist.self]
        return NasbyClient(base: URL(string: "http://music.test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    /// The page has 1, 2 and 3, and somebody else puts 8 and 9 on the playlist while it stands open.
    func testAPlaylistInAnotherOrderKeepsWhatSomebodyElsePutOnIt() async throws {
        let nas = nas(playlist: [1, 2, 3, 8, 9])
        try await nas.arrangePlaylist(7, songs: [2, 1, 3])
        XCTAssertEqual(OnePlaylist.songs.value, [2, 1, 3, 8, 9])
        try await nas.arrangePlaylist(7, songs: [2, 3], without: [1])
        XCTAssertEqual(OnePlaylist.songs.value, [2, 3, 8, 9])
        // And one that somebody else took off is off: it isn't even asked for
        OnePlaylist.songs.value = [2, 8, 9]
        try await nas.arrangePlaylist(7, songs: [3, 2])
        XCTAssertEqual(OnePlaylist.sent.value, [2, 8, 9])
        // The last one of all is taken off
        OnePlaylist.songs.value = [2]
        try await nas.arrangePlaylist(7, songs: [], without: [2])
        XCTAssertEqual(OnePlaylist.songs.value, [])
    }

    /// 2 is taken off, and 3 goes up before the NAS has answered. That holds as well when the first of the two didn't get there.
    func testTwoQuickChangesToAPlaylistBothHold() async throws {
        for fails in [false, true] {
            let nas = nas(playlist: [1, 2, 3, 9])
            OnePlaylist.refuses.value = fails
            do {
                try await nas.arrangePlaylist(7, songs: [1, 3], without: [2])
                XCTAssertFalse(fails)
            } catch {
                XCTAssertTrue(fails, "\(error)")
                XCTAssertEqual(OnePlaylist.songs.value, [1, 2, 3, 9])
            }
            try await nas.arrangePlaylist(7, songs: [3, 1], without: [2])
            XCTAssertEqual(OnePlaylist.songs.value, [3, 1, 9])
        }
    }

    /// An audiobook's parts are given their length as a song's tags write it, and it's read back from that.
    @MainActor func testALengthIsReadBackAsItWasWritten() {
        for seconds in [0.0, 59, 60, 225, 3599, 3600, 36_061] {
            XCTAssertEqual(MusicPlayer.seconds(MusicPlayer.clock(seconds)), seconds)
        }
        XCTAssertNil(MusicPlayer.seconds("about an hour"))
    }

    func testWhichRecordingsKeepTheirPlace() {
        func track(_ name: String, genre: String? = nil) -> Item { Item(id: 1, path: "x/\(name)", name: name, genre: genre) }
        XCTAssertTrue(Listening.isLong(track("Small Hours at Sea.M4B"), 0))
        XCTAssertTrue(Listening.isLong(track("ep12.mp3", genre: "Podcast"), 60))
        XCTAssertTrue(Listening.isLong(track("talk.mp3", genre: "Spoken Word"), 60))
        XCTAssertTrue(Listening.isLong(track("concert.flac", genre: "Classical"), 20 * 60))
        XCTAssertFalse(Listening.isLong(track("song.mp3", genre: "Rock"), 19 * 60 + 59))
        XCTAssertFalse(Listening.isLong(track("song.mp3"), 0))
    }

    /// The cover is what a book's parts and a show's episodes are shown with, on the lock screen as well.
    @MainActor func testWhatPlaysKnowsThatItsCoverIsMarked() throws {
        func title(_ marked: String, file: String = "null") throws -> LibOne {
            let read = JSONDecoder()
            read.keyDecodingStrategy = .convertFromSnakeCase
            return try read.decode(LibOne.self, from: Data(#"""
            {"id": 1, "kind": "show", "title": "X", "cover": 1, "genres": [], "sensitive": \#(marked), "files": [
                {"id": 5, "title": "One", "season": 1, "episode": 1, "name": "a.mkv", "path": "TV/a.mkv", "position": 0, "done": false, "sensitive": \#(file)}]}
            """#.utf8))
        }
        let marked = try title("true"), plain = try title("false"), older = try title("null"), still = try title("false", file: "true")
        XCTAssertEqual(marked.plays(marked.files[0]).sensitive, true)
        XCTAssertEqual(Watching.queue(marked, playing: 5).map(\.item.sensitive), [true])
        XCTAssertNotEqual(plain.plays(plain.files[0]).sensitive, true)
        XCTAssertNil(older.plays(older.files[0]).sensitive)
        XCTAssertEqual(still.plays(still.files[0]).sensitive, true)

        // A video in Photos takes the mark it has now, whatever it had when the list came
        let client = NasbyClient(base: URL(string: "http://127.0.0.1:1")!)
        var shot = client.shot(Item(id: 3, path: "Videos/a.mp4", name: "a.mp4", kind: "video", sensitive: false))
        XCTAssertEqual(shot.film?.sensitive, false)
        shot.sensitive = true
        XCTAssertEqual(shot.film?.sensitive, true)
        XCTAssertEqual(Playable.immich(id: "a", name: "b", sensitive: true).sensitive, true)
        XCTAssertNil(Playable.immich(id: "a", name: "b").sensitive)
        XCTAssertNil(client.shot(Item(id: 4, path: "a.jpg", name: "a.jpg", kind: "image")).film)
    }

    func testAStepBackOrOn() {
        XCTAssertEqual(Listening.skip(30, from: 10, of: 90), 40)
        XCTAssertEqual(Listening.skip(-15, from: 10, of: 90), 0)
        XCTAssertNil(Listening.skip(30, from: 70, of: 90))          // on to the next part
        XCTAssertEqual(Listening.skip(30, from: 70, of: 0), 100)    // how long it runs isn't known yet
        // A speed that was never kept, or isn't offered, is the usual one
        XCTAssertEqual(Listening.speed(0), 1)
        XCTAssertEqual(Listening.speed(1.5), 1.5)
        XCTAssertEqual(Listening.speed(3), 1)
    }

    /// Paused here, and listened to in a browser since.
    func testFurtherOnInABrowser() {
        XCTAssertTrue(Listening.further((2, 5), than: (1, 900)))        // another part of the book
        XCTAssertTrue(Listening.further((1, 960), than: (1, 900)))
        XCTAssertFalse(Listening.further((1, 910), than: (1, 900)))     // what it said itself, a moment ago
        XCTAssertFalse(Listening.further((1, 60), than: (1, 900)))      // the NAS wasn't told how far it had got here
        XCTAssertFalse(Listening.further((0, 960), than: (1, 900)))
    }

    func testMixingKeepsTheSongThatsOn() {
        let songs = (1...30).map { Item(id: $0, path: "m/\($0).mp3", name: "\($0).mp3") }
        let mixed = Listening.mixed(songs, from: 11)
        XCTAssertEqual(mixed.first?.id, 12)
        XCTAssertEqual(mixed.count, 30)
        XCTAssertEqual(Set(mixed.map(\.id)), Set(1...30))
        XCTAssertNotEqual(mixed.dropFirst().map(\.id), songs.map(\.id).filter { $0 != 12 })
    }

    /// "Continue listening", from the NAS's own reply.
    func testWhatWasLeftPartWay() throws {
        let reply = Data(#"[{"id": 4035, "path": "Audiobooks/Small Hours at Sea.m4b", "name": "Small Hours at Sea.m4b", "ext": ".m4b", "artist": "Jonah Reyes", "album": "Small Hours at Sea", "title": null, "track_artist": "Jonah Reyes", "track": null, "length": "3:00", "year": "2021", "genre": null, "position": 45.5, "duration": 4545.5}, {"id": 7, "path": "a.mp3", "name": "a.mp3", "ext": ".mp3", "position": 720, "duration": null}]"#.utf8)
        let left: [PartWay] = try NasbyClient.decode(reply)
        XCTAssertEqual(left[0].track.songName, "Small Hours at Sea")
        XCTAssertEqual(left[0].share ?? 0, 0.01, accuracy: 0.001)
        XCTAssertEqual(left[0].timeLeft, "1 h 15 min left")
        XCTAssertEqual(left[0].who, "Jonah Reyes")
        XCTAssertNil(left[1].share)
        XCTAssertEqual(left[1].timeLeft, "at 12 min")
        XCTAssertNil(left[1].who)
    }

    /// Not music, but opened from the same place as an audiobook: a book, also for an account that's kept to some folders.
    /// A NAS with switches draws a PDF's pages for that one too, and one from before them doesn't.
    func testWhichBooksAreReadHere() {
        func book(_ ext: String) -> LibFile { LibFile(id: 1, title: "T", name: "f\(ext)", path: "x/f\(ext)", ext: ext, position: 0, done: false) }
        func kept(to folders: [String], _ rights: [String]?) -> Me {
            Me(name: "Mira", role: "viewer", owner: false, home: "Users/mira", folders: folders, rights: rights, admin: rights == nil ? nil : false)
        }
        XCTAssertTrue(LibraryOneView.reads(book(".pdf"), for: kept(to: ["Books"], [])), "with switches")
        XCTAssertFalse(LibraryOneView.reads(book(".pdf"), for: kept(to: ["Books"], nil)), "without them")
        for me in [nil, kept(to: [], []), kept(to: [], nil)] { XCTAssertTrue(LibraryOneView.reads(book(".pdf"), for: me)) }
        for me in [nil, kept(to: ["Books"], []), kept(to: ["Books"], nil)] {
            XCTAssertTrue(LibraryOneView.reads(book(".epub"), for: me))
            XCTAssertTrue(LibraryOneView.reads(book(".cbz"), for: me))
            XCTAssertFalse(LibraryOneView.reads(book(".mobi"), for: me))
        }
    }
}
