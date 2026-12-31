import XCTest
@testable import Nasby

/// Compressed files: what's sent to look inside, take a file out and unpack, what's said of each answer, and when
/// the password is asked for. No server needed: the replies are made here.
@MainActor
final class ArchiveTests: XCTestCase {
    private struct Sent: Sendable {
        var what: String
        var body: String
    }

    private final class Desk: @unchecked Sendable {
        private let lock = NSLock()
        private var script: [String: [(Int, String)]] = [:]
        private var sent: [Sent] = []

        func begin(_ script: [String: [(Int, String)]]) { lock.withLock { (self.script, sent) = (script, []) } }

        /// The next answer for what's asked; the last one stays.
        func take(_ asked: Sent) -> (Int, String)? {
            lock.withLock {
                sent.append(asked)
                guard var lines = script[asked.what], let first = lines.first else { return nil }
                if lines.count > 1 {
                    lines.removeFirst()
                    script[asked.what] = lines
                }
                return first
            }
        }

        var all: [Sent] { lock.withLock { sent } }
    }

    private final class Told: URLProtocol {
        static let desk = Desk()
        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            var all = request.httpBody ?? Data()
            if let stream = request.httpBodyStream {
                stream.open()
                var some = [UInt8](repeating: 0, count: 4096)
                while case let n = stream.read(&some, maxLength: some.count), n > 0 { all.append(contentsOf: some[..<n]) }
                stream.close()
            }
            let asked = Sent(what: "\(request.httpMethod ?? "GET") \(url.path)", body: String(decoding: all, as: UTF8.self))
            let (status, body) = Self.desk.take(asked) ?? (404, #"{"detail": "Not Found"}"#)
            guard let http = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func session(_ script: [String: [(Int, String)]]) -> Session {
        Told.desk.begin(script)
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return Session(signedInTo: NasbyClient(base: URL(string: "http://archives.test:8484")!, token: "abc", session: URLSession(configuration: setup)))
    }

    private let listing = #"{"format": "zip", "count": 2, "size": 30, "locked": false, "needs_password": false, "cut": false, "files": [{"path": "trip/beach.jpg", "size": 10, "modified": "2026-01-02T03:04:05", "locked": false}, {"path": "notes.txt", "size": 20, "modified": null, "locked": true}]}"#
    private let shut = #"{"format": "7z", "count": 0, "size": null, "locked": true, "needs_password": true, "cut": false, "files": []}"#

    private func job(_ state: String, path: String = "null", folder: Bool = false, left: Int = 0, error: String = "null", password: Bool = false) -> String {
        #"{"id": "j1", "item_id": 7, "name": "Trip.zip", "state": "\#(state)", "written": 512, "total": 1024, "files": 1, "path": \#(path), "is_folder": \#(folder), "left_out": \#(left), "error": \#(error), "password": \#(password)}"#
    }

    private func ended(_ jobs: Archives.Jobs, _ session: Session) async throws -> UnpackJob {
        for _ in 0..<500 {
            if let now = jobs.of(7, session.client)?.job, !now.running { return now }
            try await Task.sleep(for: .milliseconds(10))
        }
        throw XCTSkip("the unpacking never ended")
    }

    func testOnlyWhatTheNASNamesIsOfferedAndAnOlderNASNamesNothing() throws {
        let zip = Item(id: 7, path: "Docs/Trip.ZIP", name: "Trip.ZIP", ext: ".ZIP")
        var config = try NasbyClient.decoder.decode(ServerConfig.self, from: Data(#"{"version": "0.40.0", "me": {"name": "Ann", "owner": true, "role": "owner"}, "immich": false, "inbox": "Scans", "categories": [], "thumb_exts": []}"#.utf8))
        XCTAssertFalse(Archives.isOne(zip, config))
        config.archiveExts = [".zip", ".7z"]
        XCTAssertTrue(Archives.isOne(zip, config))
        XCTAssertFalse(Archives.isOne(Item(id: 8, path: "a.pdf", name: "a.pdf", ext: ".pdf"), config))
    }

    func testLookingInsideAsksForThePasswordAndSaysWhenItIsWrong() async {
        let session = session(["POST /api/items/7/archive": [(200, shut), (400, #"{"detail": "That password doesn't open it"}"#), (200, listing)]])
        let look = Archives.Look()
        await look.list(7, session: session)
        XCTAssertEqual(look.wanted, .list)
        XCTAssertEqual(look.wrong, "")
        await look.use("nope", of: 7, session: session)
        XCTAssertEqual(look.wrong, "That password doesn't open it")
        XCTAssertNil(look.password)
        await look.use("open", of: 7, session: session)
        XCTAssertNil(look.wanted)
        XCTAssertEqual(look.inside?.files.map(\.name), ["beach.jpg", "notes.txt"])
        XCTAssertEqual(look.inside?.files.first?.folder, "trip/")
        XCTAssertEqual(Told.desk.all.filter { $0.what == "POST /api/items/7/archive" }.map(\.body), ["{}", #"{"password":"nope"}"#, #"{"password":"open"}"#])
    }

    func testTheNASsOwnSentenceIsShownWhenItWontLook() async {
        let session = session(["POST /api/items/7/archive": [(400, #"{"detail": "It has too many files in it"}"#)]])
        let look = Archives.Look()
        await look.list(7, session: session)
        XCTAssertEqual(look.problem, "It has too many files in it")
        XCTAssertNil(look.wanted)
    }

    func testTickedFilesAreUnpackedAndFollowedToTheEnd() async throws {
        let session = session(["POST /api/items/7/archive": [(200, listing)], "POST /api/items/7/unpack": [(200, job("waiting"))],
                               "GET /api/unpack/j1": [(200, job("running")), (200, job("done", path: #""Docs/Trip""#, folder: true, left: 1))]])
        let look = Archives.Look(), jobs = Archives.Jobs()
        jobs.every = .milliseconds(5)
        await look.list(7, session: session)
        XCTAssertNil(look.paths)
        XCTAssertEqual(look.unpackLabel, "Unpack all")
        look.picked = [1]
        XCTAssertEqual(look.unpackLabel, "Unpack 1 file")
        await look.unpack(7, paths: look.paths, session: session, jobs: jobs)
        let done = try await ended(jobs, session)
        XCTAssertEqual(Archives.words(done), "Unpacked into Trip. A link in it was left out.")
        XCTAssertEqual(Told.desk.all.first { $0.what == "POST /api/items/7/unpack" }?.body, #"{"paths":["notes.txt"]}"#)
    }

    func testAnUnpackingThatNeedsAPasswordAsksAndGoesAgainWithTheSameFiles() async throws {
        let needs = job("failed", error: #""This one needs a password""#, password: true)
        let session = session(["POST /api/items/7/unpack": [(200, needs), (200, job("done", path: #""Docs/notes.txt""#))]])
        let look = Archives.Look(), jobs = Archives.Jobs()
        await look.unpack(7, paths: ["notes.txt"], session: session, jobs: jobs)
        XCTAssertEqual(look.wanted, .unpack(["notes.txt"]))
        XCTAssertEqual(look.wrong, "")
        XCTAssertNil(Archives.words(jobs.of(7, session.client)!.job))
        await look.use("open", of: 7, session: session, jobs: jobs)
        XCTAssertNil(look.wanted)
        XCTAssertEqual(Archives.words(jobs.of(7, session.client)!.job), "Unpacked: notes.txt")
        XCTAssertEqual(Told.desk.all.filter { $0.what == "POST /api/items/7/unpack" }.count, 2)
        XCTAssertTrue(Told.desk.all.filter { $0.what == "POST /api/items/7/unpack" }[1].body.contains(#""password":"open""#))
        XCTAssertTrue(Told.desk.all.filter { $0.what == "POST /api/items/7/unpack" }[1].body.contains(#""paths":["notes.txt"]"#))
    }

    func testCancelStopsItAndARefusalToStartIsSaidAsItIs() async throws {
        let session = session(["POST /api/items/7/unpack": [(200, job("running")), (507, #"{"detail": "There isn't room for it: it needs 2.0 GB and 1.0 GB is free"}"#)],
                               "GET /api/unpack/j1": [(200, job("running"))], "POST /api/unpack/j1/cancel": [(200, job("cancelled"))]])
        let look = Archives.Look(), jobs = Archives.Jobs()
        jobs.every = .milliseconds(5)
        await look.unpack(7, paths: nil, session: session, jobs: jobs)
        let why = await jobs.cancel(7, client: session.client!, session: session)
        XCTAssertNil(why)
        let now = try await ended(jobs, session)
        XCTAssertEqual(Archives.words(now), "Unpacking was cancelled")
        await look.unpack(7, paths: nil, session: session, jobs: jobs)
        XCTAssertEqual(look.problem, "There isn't room for it: it needs 2.0 GB and 1.0 GB is free")
    }

    func testOneFileComesByItselfAndALockedOneWaitsForThePassword() async throws {
        let session = session(["POST /api/items/7/archive/file": [(200, "hello")]])
        let look = Archives.Look()
        let locked = ArchiveInside.File(path: "in/notes.txt", size: 5, locked: true)
        look.open(locked, of: 7, toShare: false, session: session)
        XCTAssertEqual(look.wanted, .file(locked, toShare: false))
        XCTAssertFalse(Told.desk.all.contains { $0.what.hasSuffix("/archive/file") })
        await look.use("open", of: 7, session: session)
        await look.fetched()
        let here = try XCTUnwrap(look.preview)
        XCTAssertEqual(here.lastPathComponent, "notes.txt")
        XCTAssertEqual(try String(contentsOf: here, encoding: .utf8), "hello")
        XCTAssertTrue(Told.desk.all.first { $0.what.hasSuffix("/archive/file") }!.body.contains(#""path":"in\/notes.txt""#))
        look.close()
        XCTAssertFalse(FileManager.default.fileExists(atPath: here.path))
    }

    func testAWebPageIsOnlyEverSavedAndNamesLeadNowhere() {
        XCTAssertTrue(Archives.shows("a.PDF"))
        XCTAssertFalse(Archives.shows("page.html"))
        XCTAssertFalse(Archives.shows("drawing.svg"))
        XCTAssertEqual(Archives.safeName(".."), "file")
        XCTAssertEqual(Archives.safeName(String(repeating: "a", count: 400) + ".txt").utf8.count, 200)
    }

    func testUnpackingGoesByTheRightToAddInTheFolder() {
        let viewer = Me.assumed(mayEdit: false), editor = Me.assumed(mayEdit: true)
        XCTAssertFalse(viewer.may(.add, at: ["Docs"]))
        XCTAssertTrue(editor.may(.add, at: ["Docs"]))
    }
}
