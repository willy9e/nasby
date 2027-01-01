import XCTest
@testable import Nasby

/// Import from Immich: what the NAS says in each state, what's offered then, and what's said and sent. The replies are made here, after
/// the ones the NAS gives.
@MainActor
final class ImmichImportTests: XCTestCase {
    // ---------------------------------------------------------------- the NAS's replies

    private static let accounts = #"[{"who": "owner", "name": "Owner", "into": "Photos/Imported/Immich"}, {"who": "user:1", "name": "Ann", "into": "Users/Ann/Photos/Imported/Immich"}]"#
    private static let counts = #"""
    {"photos": 3, "videos": 0, "archived": 1, "favorites": 1, "dates": 3, "places": 1, "stars": 1, "descriptions": 1, "edits": 0, "albums": 1, "people": 1,
     "tags": 0, "in_immich": 0, "bytes": 9505, "here": 1, "compare": 0, "new": 2, "need": 7347, "came": 0, "gone": 0, "free": 812000000000}
    """#

    private func reply(_ status: String, busy: Bool = false, connected: String = "null") throws -> ImmichImport {
        try NasbyClient.decoder.decode(ImmichImport.self, from: Data(
            #"{"connected": \#(connected), "accounts": \#(Self.accounts), "busy": \#(busy), "status": \#(status)}"#.utf8))
    }

    /// `more` stands first: of a name that's there twice, the decoder takes the first.
    private func status(_ state: String, _ more: String = "") throws -> ImmichImport.Status {
        try XCTUnwrap(try reply(#"""
        {"state": "\#(state)"\#(more), "who": "owner", "name": "Owner", "into": "Photos/Imported/Immich", "url": "http://192.168.1.20:2283", "message": "Words",
         "done": 2, "total": 3, "bytes": 2122, "copied": 1, "found": 1, "laid": {"favorites": 1, "archived": 1, "albums": 0}, "counts": \#(Self.counts),
         "left_out": [{"what": "trash", "n": 1, "why": "In Immich's trash"}, {"what": "comments", "n": null, "why": "Comments and likes"}], "missing": [],
         "problems": [], "problem_total": 0, "at": "2027-01-01T18:16:35+00:00", "key_kept": true, "can_go_on": false, "waiting_details": 2,
         "waiting_faces": 1, "faces_off": true}
        """#).status)
    }

    func testEachStateIsRead() throws {
        let nothing = try reply("null")
        XCTAssertNil(nothing.status)
        XCTAssertEqual(nothing.accounts.map(\.who), ["owner", "user:1"])
        XCTAssertFalse(nothing.busy)
        for state in ["counting", "counted", "running", "stopped", "done", "failed"] {
            let s = try status(state)
            XCTAssertEqual(s.state, state)
            XCTAssertEqual(s.counts?.new, 2)
            XCTAssertEqual(s.counts?.inImmich, 0)
            XCTAssertEqual(s.counts?.free, 812_000_000_000)
            XCTAssertEqual(s.leftOut.map(\.what), ["trash", "comments"])
            XCTAssertNil(s.leftOut.last?.n)
            XCTAssertTrue(s.keyKept)
            XCTAssertEqual(s.waitingDetails, 2)
            XCTAssertTrue(s.facesOff)
        }
    }

    /// As it's right after counting began, and of a count that failed: no counts, no lists.
    func testWhatIsMissingOrUnknownTakesNothingElseWithIt() throws {
        let bare = try XCTUnwrap(try reply(#"{"state": "failed", "reason": "refused", "message": "Immich refused the key", "counts": null, "new_thing": [1]}"#).status)
        XCTAssertEqual(bare.reason, "refused")
        XCTAssertNil(bare.counts)
        XCTAssertEqual(bare.leftOut, [])
        XCTAssertFalse(bare.canGoOn)
        let odd = try status("running", #", "done": "many", "laid": null, "problems": [{"name": "A.jpg"}], "missing": [{"permission": "album.read"}], "more": {}"#)
        XCTAssertEqual(odd.state, "running")
        XCTAssertEqual(odd.laid, ImmichImport.Laid())
        XCTAssertEqual(odd.problems.first?.name, "A.jpg")
        XCTAssertEqual(odd.missing.first?.needed, false)
        let counts = try NasbyClient.decoder.decode(ImmichImport.Counts.self, from: Data(#"{"photos": 5, "albums": null}"#.utf8))
        XCTAssertEqual(counts.photos, 5)
        XCTAssertNil(counts.albums)
        // Something else's reply isn't taken for a NAS that can
        XCTAssertThrowsError(try NasbyClient.decoder.decode(ImmichImport.self, from: Data(#"{"ok": true}"#.utf8)))
    }

    // ---------------------------------------------------------------- what's offered

    func testWhichStepIsShown() throws {
        XCTAssertEqual(ImmichImportView.screen(nil, showsForm: false), .connect)
        let steps: [String: ImmichImportView.Screen] = ["counting": .counting, "counted": .counted, "running": .running, "stopped": .stopped,
                                                        "done": .done, "failed": .connect, "something new": .connect]
        for (state, screen) in steps {
            XCTAssertEqual(ImmichImportView.screen(try status(state), showsForm: false), screen, state)
        }
        // "Back" leaves what's over, never what runs
        XCTAssertEqual(ImmichImportView.screen(try status("counted"), showsForm: true), .connect)
        XCTAssertEqual(ImmichImportView.screen(try status("running"), showsForm: true), .running)
        XCTAssertEqual(ImmichImportView.screen(try status("counting"), showsForm: true), .counting)
    }

    func testWhichKeyIsUsed() throws {
        typealias V = ImmichImportView
        let settings = "http://nas.local:2283"
        XCTAssertEqual(V.connection(who: "owner", status: nil, connected: nil, another: false), .typed)
        XCTAssertEqual(V.connection(who: "owner", status: nil, connected: settings, another: false), .settings(settings))
        XCTAssertEqual(V.connection(who: "owner", status: nil, connected: settings, another: true), .typed)
        XCTAssertEqual(V.connection(who: "owner", status: try status("counted"), connected: settings, another: false), .kept("http://192.168.1.20:2283"))
        // Another account's photos need another key
        XCTAssertEqual(V.connection(who: "user:1", status: try status("counted"), connected: nil, another: false), .typed)
        XCTAssertEqual(V.connection(who: "owner", status: try status("done", #", "key_kept": false"#), connected: nil, another: false), .typed)
        // A key that was refused is no use; one that lacks a permission can be given it
        let refused = try status("failed", #", "reason": "refused""#)
        XCTAssertEqual(V.connection(who: "owner", status: refused, connected: nil, another: false), .typed)
        let lacks = try status("stopped", #", "reason": "refused", "missing": [{"permission": "asset.download", "why": "to copy them", "needed": true}]"#)
        XCTAssertEqual(V.connection(who: "owner", status: lacks, connected: nil, another: false), .kept("http://192.168.1.20:2283"))
    }

    func testChangingTheAccountChangesTheFolderUnlessItWasTyped() throws {
        let now = try reply("null")
        XCTAssertEqual(ImmichImportView.who(nil, in: now), "owner")
        XCTAssertEqual(ImmichImportView.who("user:9", in: now), "owner")
        XCTAssertEqual(ImmichImportView.into(nil, who: "owner", in: now), "Photos/Imported/Immich")
        XCTAssertEqual(ImmichImportView.into(nil, who: "user:1", in: now), "Users/Ann/Photos/Imported/Immich")
        XCTAssertEqual(ImmichImportView.into("Old photos", who: "user:1", in: now), "Old photos")
    }

    func testTheKeyIsGoneOnceItIsSent() {
        var form = ImmichForm()
        XCTAssertFalse(form.isFilled(for: .typed))
        XCTAssertTrue(form.isFilled(for: .settings("http://nas:2283")))
        (form.address, form.key) = (" http://nas.local:2283 ", "Made-Up-Key\n")
        XCTAssertTrue(form.isFilled(for: .typed))
        let sent = form.take(for: .typed, who: "owner", into: " Photos ")
        XCTAssertEqual(sent, ["url": "http://nas.local:2283", "key": "Made-Up-Key", "who": "owner", "into": "Photos"])
        XCTAssertEqual(form.key, "")
        // With a key the NAS already has, none goes along, whatever stood in the field
        form.key = "Left-Over"
        XCTAssertNil(form.take(for: .kept("http://nas:2283"), who: "owner", into: "Photos")["key"])
        XCTAssertEqual(form.key, "")
    }

    func testWhetherThereIsRoomAndWhatTheButtonSays() throws {
        func counts(_ more: String) throws -> ImmichImport.Counts {
            try NasbyClient.decoder.decode(ImmichImport.Counts.self, from: Data("{\(more)}".utf8))
        }
        let spare = ImmichImportView.spare
        XCTAssertNil(ImmichImportView.short(try counts(#""new": 2, "need": 100, "free": \#(spare + 100)"#)))
        XCTAssertEqual(ImmichImportView.short(try counts(#""new": 2, "need": 100, "free": \#(spare)"#)), 100)
        XCTAssertNil(ImmichImportView.copying(try counts(#""new": 2, "need": 100, "free": 0"#)))
        XCTAssertEqual(ImmichImportView.copying(try counts(#""new": 2, "need": 100, "free": 812000000000"#)), "Copy them to Nasby")
        XCTAssertEqual(ImmichImportView.copying(try counts(#""new": 0, "here": 4"#)), "Add their albums and favorites")
        XCTAssertNil(ImmichImportView.copying(try counts(#""new": 0, "came": 4, "free": 0"#)))
    }

    // ---------------------------------------------------------------- the words

    func testTheWords() throws {
        XCTAssertEqual(ImmichImportView.title(stopped: "away"), "Immich isn't answering")
        XCTAssertEqual(ImmichImportView.title(stopped: "you"), "Paused")
        XCTAssertEqual(ImmichImportView.title(stopped: "a new one"), "Stopped")
        for reason in ["restart", "refused", "immich", "full", "drive", "folder", "account", "nasby"] {
            XCTAssertNotEqual(ImmichImportView.title(stopped: reason), "Stopped", reason)
        }
        XCTAssertEqual(ImmichImportView.here(try status("stopped")), "2 of 3 are here and checked. Nothing is lost, and Nasby goes on where it stopped.")
        XCTAssertNil(ImmichImportView.here(try status("stopped", #", "total": 0"#)))
        XCTAssertEqual(ImmichImportView.notCome(3, listed: 3), "3 didn't come over")
        XCTAssertEqual(ImmichImportView.notCome(70, listed: 50), "70 didn't come over (the first 50 are listed)")
        XCTAssertEqual(ImmichImportView.plain("http://nas.local:2283/"), "nas.local:2283")
        XCTAssertEqual(ImmichImportView.onlyReads, "Nasby only reads from Immich. Nothing there is changed or deleted.")
    }

    func testWhatIsListedBeforeAndAfter() throws {
        let counts = try XCTUnwrap(try status("counted").counts)
        XCTAssertEqual(ImmichImportView.facts(counts, facesOff: false).map(\.label),
                       ["Already on this NAS", "Albums", "People with a name", "Favorites", "Archived", "Dates, places and stars", "Free space"])
        XCTAssertEqual(ImmichImportView.facts(counts, facesOff: false).first { $0.label == "Dates, places and stars" }?.note,
                       "3 with a date, 1 with a place, 1 with stars")
        let after = ImmichImportView.after(try status("done"))
        XCTAssertEqual(after.map(\.label), ["Already on this NAS", "Archived", "People with a name", "Dates, places, stars and tags"])
        XCTAssertTrue(after[2].note.hasPrefix("Their names wait"))
        XCTAssertEqual(ImmichImportView.names(waiting: 2, off: false), "The names follow as Nasby finds the faces: 2 photos to go")
    }

    // ---------------------------------------------------------------- what's asked

    private struct Sent: Sendable { var what: String, body: Data }

    private final class Desk: @unchecked Sendable {
        private let lock = NSLock()
        private var says: [String: (Int, String)] = [:]
        private var sent: [Sent] = []

        func begin(_ says: [String: (Int, String)]) { lock.withLock { (self.says, sent) = (says, []) } }
        func take(_ asked: Sent) -> (Int, String)? { lock.withLock { sent.append(asked); return says[asked.what] } }
        var all: [Sent] { lock.withLock { sent } }
    }

    private final class Told: URLProtocol {
        static let desk = Desk()

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            var body = request.httpBody ?? Data()
            if let stream = request.httpBodyStream {
                stream.open()
                defer { stream.close() }
                var some = [UInt8](repeating: 0, count: 4096)
                while case let n = stream.read(&some, maxLength: some.count), n > 0 { body.append(contentsOf: some[..<n]) }
            }
            let said = Self.desk.take(Sent(what: "\(request.httpMethod ?? "GET") \(url.path)", body: body)) ?? (404, #"{"detail": "Not Found"}"#)
            guard let http = HTTPURLResponse(url: url, statusCode: said.0, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(said.1.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ says: [String: (Int, String)]) -> NasbyClient {
        Told.desk.begin(says)
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://immich.test:8484")!, token: "abc", session: URLSession(configuration: setup), patience: 60)
    }

    func testATooOldNASHasNoImportFromImmich() async throws {
        let owner = try await nas([:]).immichImport()
        XCTAssertNil(owner)
        // An address a NAS doesn't know is refused to everybody but the owner
        let admin = try await nas(["GET /api/import/immich": (403, #"{"detail": "Your account can't do that."}"#)]).immichImport()
        XCTAssertNil(admin)
        let here = try await nas(["GET /api/import/immich": (200, #"{"connected": null, "accounts": [], "busy": false, "status": null}"#)]).immichImport()
        XCTAssertNotNil(here)
        do {
            _ = try await nas(["GET /api/import/immich": (500, #"{"detail": "It broke"}"#)]).immichImport()
            XCTFail("A NAS with trouble isn't one that's too old")
        } catch {}
    }

    func testWhatIsSent() async throws {
        let ok = (200, #"{"ok": true}"#)
        let client = nas(["POST /api/import/immich/count": ok, "POST /api/import/immich/start": ok, "POST /api/import/immich/cancel": ok,
                          "POST /api/import/immich/forget": ok])
        try await client.countImmich(["who": "owner", "key": "Made-Up-Key"])
        try await client.startImmich()
        try await client.stopImmich()
        try await client.forgetImmichKey()
        XCTAssertEqual(Told.desk.all.map(\.what), ["POST /api/import/immich/count", "POST /api/import/immich/start", "POST /api/import/immich/cancel",
                                                   "POST /api/import/immich/forget"])
        func body(_ at: Int) throws -> [String: String] { try JSONDecoder().decode([String: String].self, from: Told.desk.all[at].body) }
        XCTAssertEqual(try body(0), ["who": "owner", "key": "Made-Up-Key"])
        XCTAssertEqual(try body(1), [:])
        // It went to the NAS, and this device kept none of it
        XCTAssertFalse("\(UserDefaults.standard.dictionaryRepresentation())".contains("Made-Up-Key"))
    }
}
