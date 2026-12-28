import XCTest
@testable import Nasby

/// What the app does with what a newer Nasby can do: a sender's own key with an upload, a folder that
/// isn't made inside one that's gone, and saving over a file. An older NAS is asked for nothing it lacks.
@MainActor
final class NewAbilitiesTests: XCTestCase {
    struct Asked: Sendable {
        var what: String
        var url: URL
        var body: Data
        func query(_ name: String) -> String? { URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == name }?.value }
    }

    /// A NAS that says what it's told to.
    final class Fake: URLProtocol {
        static let says = Locked<@Sendable (Asked) -> (Int, String)>({ _ in (404, #"{"detail": "Not Found"}"#) })
        static let asked = Locked<[Asked]>([])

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
            let asked = Asked(what: "\(request.httpMethod ?? "GET") \(url.path)", url: url, body: body)
            Self.asked.value.append(asked)
            let (status, text) = asked.what == "GET /api/health" ? (200, #"{"ok": true, "version": "0.29.1"}"#) : Self.says.value(asked)
            guard let http = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(text.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ says: @escaping @Sendable (Asked) -> (Int, String)) -> NasbyClient {
        Fake.says.value = says
        Fake.asked.value = []
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Fake.self]
        return NasbyClient(base: URL(string: "http://\(UUID().uuidString.lowercased()).test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func file(_ name: String, _ words: String) throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        let file = folder.appendingPathComponent(name)
        try Data(words.utf8).write(to: file)
        return file
    }

    private func until(_ line: UInt = #line, _ isSo: () -> Bool) async {
        for _ in 0..<200 where !isSo() { try? await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    // ------------------------------------------------------------ a key with each upload

    func testAFileThatIsTriedAgainGoesWithTheSameKey() async throws {
        let client = nas { $0.what == "POST /api/fs/upload" ? (507, #"{"detail": "No room"}"#) : (200, #"{"path": "Documents", "folders": [], "files": []}"#) }
        let session = Session(signedInTo: client), uploads = Uploads()
        func keys() -> [String?] { Fake.asked.value.filter { $0.what == "POST /api/fs/upload" }.map { $0.query("key") } }
        uploads.send(files: [try file("a.txt", "one"), try file("b.txt", "two")], to: "Documents", with: session)
        await until { !uploads.busy && keys().count == 2 }
        uploads.tryAgain(with: session)
        await until { !uploads.busy && keys().count == 4 }
        let sent = keys().compactMap(\.self)
        XCTAssertEqual(sent.count, 4, "\(keys())")
        guard sent.count == 4 else { return }
        XCTAssertNotEqual(sent[0], sent[1])
        XCTAssertEqual(Array(sent[0...1]), Array(sent[2...3]))
        XCTAssertNotNil(sent[0].wholeMatch(of: /[A-Za-z0-9._\-]{8,100}/), sent[0])
    }
}

extension ServerTests {
    /// A NAS that can do these says so only by having the newest of them, saving over a file: the three came together, and
    /// by its version a NAS from before them can't be told apart.
    private func newerClient() async throws -> NasbyClient {
        let c = try await client()
        guard try await c.savesOver() else { throw XCTSkip("The NAS at \(Self.base) can't do this yet") }
        return c
    }

    /// The request as photo backup and the Files app send it, too: twice with one key is one file.
    func testTheNASStoresAFileWithTheSameKeyOnce() async throws {
        let c = try await newerClient(), tag = UUID().uuidString.prefix(8), name = "Keyed \(tag).txt", key = UploadKey.of("test", String(tag))
        XCTAssertEqual(key, UploadKey.of("test", String(tag)))
        XCTAssertNotEqual(key, UploadKey.of("test", "other"))
        let first = try await c.upload(Data("one".utf8), name: name, to: "Documents", key: key)
        let second = try await c.upload(Data("one".utf8), name: name, to: "Documents", key: key)
        let without = try await c.upload(Data("one".utf8), name: name, to: "Documents")
        XCTAssertEqual(second.path, first.path)
        XCTAssertEqual(without.path, "Documents/Keyed \(tag) (2).txt")
        let there = try await c.browse("Documents", sort: .newest).files.filter { $0.name.contains(tag) }
        try await c.trash(items: there.map(\.id))
    }
}

// ------------------------------------------------------------ a folder that's gone

extension NewAbilitiesTests {
    /// Photo backup's folder is made with the ones on the way. One made where somebody is looking says not to,
    /// and so does Apple's Files.
    func testEveryNewFolderSaysWhetherTheOnesOnTheWayAreMade() async throws {
        let client = nas { _ in (200, #"{"ok": true, "path": "a/b/c"}"#) }
        try await client.ensureFolder("Users/mira/Phone/2026-12")
        try await client.newFolder(in: "Bills", name: "2026", there: true)
        let sent = try Fake.asked.value.map { try JSONDecoder().decode(J.self, from: $0.body) }
        XCTAssertEqual(sent, [["path": "Users/mira/Phone", "name": "2026-12", "parents": true],
                              ["path": "Bills", "name": "2026", "there": true, "parents": false]])
    }
}

extension ServerTests {
    func testAFolderIsNotMadeInOneThatIsGoneUnlessItSaysSo() async throws {
        let c = try await newerClient(), tag = UUID().uuidString.prefix(8), gone = "Documents/Gone \(tag)"
        do {
            try await c.newFolder(in: gone, name: "New", there: true)
            XCTFail("Made in a folder that isn't there")
        } catch APIError.server(status: 409, _) {}
        try await c.ensureFolder(gone + "/New")
        let there = try await c.browse(gone).folders.map(\.name)
        XCTAssertEqual(there, ["New"])
        try await c.trash(folders: [gone])
    }
}

// ------------------------------------------------------------ saving over a file

extension NewAbilitiesTests {
    func testFilesMayWriteOnlyWhereTheNASSavesOverAndTheAccountMayChange() {
        func me(_ rights: [String]) -> Me { Me(name: "Kit", role: "editor", owner: false, rights: rights) }
        XCTAssertFalse(me(["add", "organize"]).filesPowers(file: "House/a.pdf").contains(.allowsWriting))
        XCTAssertTrue(me(["organize"]).filesPowers(file: "House/a.pdf", savesOver: true).contains(.allowsWriting))
        XCTAssertFalse(me(["add", "delete"]).filesPowers(file: "House/a.pdf", savesOver: true).contains(.allowsWriting))
    }

    func testOnlyANewerNASIsTakenToSaveOver() async throws {
        for (status, saves) in [(404, false), (405, false), (403, false), (422, true)] {
            let answer = try await nas { _ in (status, #"{"detail": "No"}"#) }.savesOver()
            XCTAssertEqual(answer, saves, "\(status)")
        }
        // Asked without saying which file: there's nothing that could be written
        XCTAssertEqual(Fake.asked.value.map { [$0.what, $0.url.query ?? "", "\($0.body.count)"] }, [["POST /api/fs/replace", "", "0"]])
    }

    /// Taken for a no, what an app wrote would be turned down for good, and never sent again.
    func testANASThatCantSayJustNowIsAskedAgain() async throws {
        for (status, says) in [(502, "Bad Gateway"), (503, #"{"detail": "Starting"}"#), (404, "Not here"), (408, #"{"detail": "Slow"}"#)] {
            let client = nas { _ in (status, says) }
            do {
                let answer = try await client.savesOver()
                XCTFail("\(status) was taken for \(answer)")
            } catch {}
            Fake.says.value = { _ in (422, #"{"detail": "No"}"#) }
            let later = try await client.savesOver()
            XCTAssertTrue(later, "\(status) was remembered")
        }
    }

    func testAChangedFileGoesOverTheOriginalAndBesideItWhenThatOneHasChanged() async throws {
        let changed = try file("a.txt", "mine")
        var client = nas { _ in (200, #"{"path": "House/a.txt", "id": 7, "bytes": 4, "state": "s2"}"#) }
        var came = try await client.saveOver(item: 7, state: "s1", with: changed, named: "a.txt", in: "House", key: "the-same-key")
        XCTAssertEqual(came, .saved(state: "s2"))
        XCTAssertEqual(Fake.asked.value.map(\.what), ["POST /api/fs/replace"])
        XCTAssertEqual([Fake.asked.value[0].query("item_id"), Fake.asked.value[0].query("state")], ["7", "s1"])
        XCTAssertEqual(Fake.asked.value[0].body, Data("mine".utf8))

        // It has changed on the NAS, or there's no telling what the app had: the original stays
        for state in ["s1", nil] {
            client = nas { $0.what == "POST /api/fs/replace" ? (409, #"{"detail": "a.txt has changed"}"#) : (200, #"{"path": "House/a (2).txt", "bytes": 4}"#) }
            came = try await client.saveOver(item: 7, state: state, with: changed, named: "a.txt", in: "House", key: "the-same-key")
            XCTAssertEqual(came, .copied(path: "House/a (2).txt"))
            XCTAssertEqual(Fake.asked.value.map(\.what), (state == nil ? [] : ["POST /api/fs/replace"]) + ["POST /api/fs/upload"])
            XCTAssertEqual(Fake.asked.value.last?.query("key"), "the-same-key")
        }
        // Another no is passed on, and nothing else is sent
        client = nas { _ in (403, #"{"detail": "Not yours"}"#) }
        do {
            _ = try await client.saveOver(item: 7, state: "s1", with: changed, named: "a.txt", in: "House", key: "the-same-key")
            XCTFail("saved")
        } catch APIError.notAllowed {}
        XCTAssertEqual(Fake.asked.value.map(\.what), ["POST /api/fs/replace"])
    }

    func testTheStateOfAnOpenedFileIsKeptByItsVersion() {
        let opened = FilesOpened(file: FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString))
        addTeardownBlock { try? FileManager.default.removeItem(at: opened.file) }
        opened.keep("s1", for: 7, as: Data("1".utf8))
        opened.keep("s2", for: 7, as: Data("2".utf8))
        XCTAssertEqual(opened.state(for: 7, as: Data("1".utf8)), "s1")
        XCTAssertEqual(opened.state(for: 7, as: Data("2".utf8)), "s2")
        XCTAssertNil(opened.state(for: 8, as: Data("1".utf8)))
    }
}

extension ServerTests {
    func testAFileIsSavedOverOnTheNASAndNothingIsLost() async throws {
        let c = try await newerClient(), tag = String(UUID().uuidString.prefix(8)), name = "Over \(tag).txt"
        let path = try await c.upload(Data("first".utf8), name: name, to: "Documents").path
        var found: Item?
        for _ in 0..<60 where found == nil {
            found = try await c.browse("Documents", sort: .newest).files.first { $0.path == path }
            if found == nil { try await Task.sleep(for: .seconds(1)) }
        }
        let item = try XCTUnwrap(found), had = Locked<String?>(nil)
        _ = try await c.download(c.fileURL(item.id), answered: { had.value = $0.value(forHTTPHeaderField: "X-OneNAS-State") })
        XCTAssertNotNil(had.value)
        let changed = FileManager.default.temporaryDirectory.appendingPathComponent("\(tag).txt")
        addTeardownBlock { try? FileManager.default.removeItem(at: changed) }
        try Data("second, longer".utf8).write(to: changed)
        let first = try await c.saveOver(item: item.id, state: had.value, with: changed, named: name, in: "Documents", key: UploadKey.new())
        guard case .saved(let state) = first else { return XCTFail("\(first)") }
        XCTAssertNotEqual(state, had.value)
        let saved = try await c.item(item.id), kept = try await c.versions(of: item.id)
        XCTAssertEqual(saved.size, 14)
        XCTAssertEqual(saved.state, state)
        XCTAssertEqual(kept.count, 1, "what was there is kept")
        try Data("third, longer still".utf8).write(to: changed)
        let late = try await c.saveOver(item: item.id, state: had.value, with: changed, named: name, in: "Documents", key: UploadKey.new())
        XCTAssertEqual(late, .copied(path: "Documents/Over \(tag) (2).txt"))
        let now = try await c.download(c.fileURL(item.id))
        XCTAssertEqual(try String(contentsOf: now, encoding: .utf8), "second, longer")
        let there = try await c.browse("Documents", sort: .newest).files.filter { $0.name.contains(tag) }
        try await c.trash(items: there.map(\.id))
    }
}
