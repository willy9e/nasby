import XCTest
@testable import Nasby

/// "Compare with the NAS again" lets go of the list of what was sent and goes by what Nasby lists. That isn't always what's there.
@MainActor
final class ComparingTests: XCTestCase {
    /// A NAS with the photos of a backup, as it answers an account that isn't the owner's.
    private struct NAS: Sendable {
        /// The files on its drives, by their path, and how big each is.
        var has: [String: Int64] = [:]
        /// Those it lists, as they were when it last went through its folders.
        var lists: [String: Int64] = [:]
        /// A folder that the owner has locked.
        var locked: String?
        /// Versions up to 0.26.0 don't say of a folder that it isn't there, and ask about that before they ask whether it's locked.
        var isOld = false
        /// It's going through its folders at this moment, and whether this account is told.
        var isLooking = false, tells = true
        /// What it says to somebody who opens a file, instead of giving it.
        var refuses: Int?
        /// The folder isn't one of this account's.
        var isElsewhere = false

        init(_ files: [String: Int64] = [:], locked: String? = nil, isOld: Bool = false) {
            (has, self.locked, self.isOld) = (files, locked, isOld)
            lists = files.filter { !isLocked($0.key) }
        }

        func isLocked(_ path: String) -> Bool { locked.map { path == $0 || path.hasPrefix($0 + "/") } ?? false }
        func isThere(_ folder: String) -> Bool { has.keys.contains { $0.hasPrefix(folder + "/") } }

        /// A file's number is its place among all of them.
        var files: [String] { Set(has.keys).union(lists.keys).sorted() }

        /// Its folders are those that have files on its drives, or on its list. A locked one is left out, and says nothing if it's asked for.
        func browse(_ folder: String) -> String {
            func names(_ files: [String: Int64]) -> [String: Int] {
                files.keys.filter { $0.hasPrefix(folder + "/") }.map { $0.dropFirst(folder.count + 1).split(separator: "/") }.filter { $0.count > 1 }
                    .reduce(into: [:]) { $0[String($1[0]), default: 0] += 1 }
            }
            let known = isLocked(folder) ? [:] : names(lists), all = (isLocked(folder) ? [:] : names(has)).mapValues { _ in 0 }.merging(known) { $1 }
            let folders = all.filter { !isLocked("\(folder)/\($0.key)") }.sorted { $0.key < $1.key }
                .map { #"{"name": "\#($0.key)", "files": \#($0.value), "bytes": 0, "mtime": null, "locked": false}"# }
            let inIt = files.enumerated().filter { Upkeep.folder($0.element) == folder && !isLocked(folder) }.compactMap { n, path in
                lists[path].map { #"{"id": \#(n), "path": "\#(path)", "name": "\#(Upkeep.name(path))", "size": \#($0)}"# }
            }
            let missing = !isOld && (isLocked(folder) || (folders.isEmpty && inIt.isEmpty && !isThere(folder))) ? #", "missing": true"# : ""
            return #"{"path": "\#(folder)", "folders": [\#(folders.joined(separator: ", "))], "files": [\#(inIt.joined(separator: ", "))]\#(missing)}"#
        }

        /// How it answers somebody who asks for the second byte of a file, which it opens on its drives for that.
        func open(_ n: Int) -> (status: Int, headers: [String: String], text: String) {
            if let refuses { return (refuses, [:], #"{"detail": "No"}"#) }
            guard files.indices.contains(n), let size = has[files[n]] else { return (404, [:], #"{"detail": "Not Found"}"#) }
            return size > 1 ? (206, ["Content-Range": "bytes 1-1/\(size)"], "x") : (416, ["Content-Range": "bytes */\(size)"], "")
        }

        /// What it says when files are to go to a folder.
        func move(to folder: String) -> (status: Int, text: String) {
            let isIn = isThere(folder), shut = (400, #"{"detail": "That's in a locked folder"}"#)
            if !isOld, isLocked(folder) { return shut }
            if !isIn { return (400, #"{"detail": "Move into an existing folder"}"#) }
            return isLocked(folder) ? shut : (200, #"{"moved": 0, "errors": []}"#)
        }
    }

    private final class Told: URLProtocol {
        /// Nil: it isn't there.
        static let nas = Locked<NAS?>(nil)
        static let asked = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let nas = Self.nas.value, let url = request.url else { return client!.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost)) }
            switch url.path {
            case "/api/browse":
                let folder = URLComponents(string: url.absoluteString)?.queryItems?.first { $0.name == "path" }?.value ?? ""
                if nas.isElsewhere { say(#"{"detail": "not found"}"#, status: 404, note: folder) } else { say(nas.browse(folder), note: folder) }
            case "/api/fs/move":
                struct Move: Decodable { var item_ids: [Int], folders: [String], to: String }
                guard request.httpMethod == "POST", let move = try? JSONDecoder().decode(Move.self, from: sent()), move.item_ids.isEmpty, move.folders.isEmpty else {
                    return say(#"{"detail": "That was to move something"}"#, status: 500, note: "something")
                }
                let answer = nas.move(to: move.to)
                say(answer.text, status: answer.status, note: move.to)
            case "/api/stats":
                if nas.tells { say(#"{"state": {"last_scan": "2026-12-27T10:00:00+00:00", "scan_running": "\#(nas.isLooking ? 1 : 0)", "ai_ok": "1"}}"#) }
                else { say(#"{"detail": "Your account can't do that"}"#, status: 403) }
            case let path where path.hasPrefix("/api/file/"):
                let answer = nas.open(Int(url.lastPathComponent) ?? -1)
                say(answer.text, status: answer.status, headers: answer.headers, note: request.value(forHTTPHeaderField: "Range") ?? "all of it")
            default: say(#"{"detail": "Not Found"}"#, status: 404)
            }
        }

        private func sent() -> Data {
            guard let stream = request.httpBodyStream else { return request.httpBody ?? Data() }
            stream.open()
            defer { stream.close() }
            var body = Data(), some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { body.append(contentsOf: some[..<n]) }
            return body
        }

        private func say(_ text: String, status: Int = 200, headers: [String: String] = [:], note: String = "") {
            guard let url = request.url,
                  let http = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers.merging(["Content-Type": "application/json"]) { $1 }) else { return }
            Self.asked.value.append(["\(request.httpMethod ?? "GET") \(url.path)", note].filter { !$0.isEmpty }.joined(separator: " "))
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(text.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func client(to nas: NAS) -> NasbyClient {
        Told.nas.value = nas
        Told.asked.value = []
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://nas.test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    /// Three photos in as many months, and the months.
    private static let photos: [String: Int64] = ["Photos/Phone/2025/2025-07/a.heic": 10, "Photos/Phone/2026/2026-11/b.heic": 20, "Photos/Phone/2026/2026-12/c.heic": 30]
    private static let months: Set<String> = ["Photos/Phone/2025/2025-07", "Photos/Phone/2026/2026-11", "Photos/Phone/2026/2026-12"]

    private func why(_ work: () async throws -> Void) async -> String? {
        do { try await work() } catch { return error.localizedDescription }
        return nil
    }

    /// The app's own backup, somebody's for as long as the test takes, with the list of what was sent to its folder.
    private func backupInUse() throws -> (backup: PhotoBackup, list: URL) {
        let backup = PhotoBackup.shared, before = backup.who, who = "ComparingTests account Kim"
        let shelf = try XCTUnwrap(FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first)
        let list = shelf.appendingPathComponent(PhotoBackup.listName(nas: "ComparingTests", folder: "Photos/Phone"))
        try FileManager.default.createDirectory(at: shelf, withIntermediateDirectories: true)
        try Data(Self.sent.utf8).write(to: list)
        backup.belong(to: who, by: "one")
        backup.folder = "Photos/Phone"
        addTeardownBlock { @MainActor in
            PhotoBackup.Choices()[who] = .init()
            backup.belong(to: before, by: nil)
            try? FileManager.default.removeItem(at: list)
        }
        return (backup, list)
    }
    private static let sent = "A1/L0/001\nB2/L0/001\nC3/L0/001\n"

    // A locked folder

    /// The owner is told of a locked folder. For everybody else it isn't there, so all of it was to be sent again, and was once it was unlocked.
    func testALockedFolderIsNoticedByOtherAccountsToo() async throws {
        for isOld in [true, false] {
            for (locked, latest) in [("Photos", "2026/2026-12"), ("Photos/Phone", "2026/2026-12"), ("Photos/Phone/2026", "2026/2026-12"), ("Photos/Phone/2026/2026-12", "2026/2026-12"),
                                     ("Photos/Phone/2026/2026-11", "2026/2026-11"), ("Photos/Phone/2025", "2025/2025-07"), ("Photos/Phone/2025/2025-07", "2025/2025-07")] {
                let month = try await PhotoBackup.unlisted(Self.months, on: client(to: NAS(Self.photos, locked: locked, isOld: isOld)))
                XCTAssertEqual(month, "Photos/Phone/\(latest)", "\(locked) is locked, isOld \(isOld)")
            }
        }
    }

    func testTheListStaysWhileTheFolderIsLocked() async throws {
        let (backup, list) = try backupInUse()
        for isOld in [true, false] {
            let nas = client(to: NAS(Self.photos, locked: "Photos/Phone", isOld: isOld))
            let words = await why { try await backup.compareAgain(on: nas, months: Self.months) }
            XCTAssertEqual(words, PhotoBackup.CantCompare.unlisted("Photos/Phone/2026/2026-12").errorDescription)
            XCTAssertEqual(try String(contentsOf: list, encoding: .utf8), Self.sent)
        }
    }

    /// That's what comparing is for: some of it has gone, or all of it.
    func testWhatIsntThereIsNoReasonToStop() async throws {
        for isOld in [true, false] {
            var nas = client(to: NAS(isOld: isOld))
            var month = try await PhotoBackup.unlisted(Self.months, on: nas)
            XCTAssertNil(month)
            XCTAssertEqual(Told.asked.value.filter { $0.hasPrefix("POST") }, ["POST /api/fs/move Photos/Phone/2026", "POST /api/fs/move Photos/Phone/2025"],
                           "A year that isn't there is asked about once, and not each of its months")
            nas = client(to: NAS(Self.photos.filter { !$0.key.contains("2026-11") }, isOld: isOld))
            month = try await PhotoBackup.unlisted(Self.months, on: nas)
            XCTAssertNil(month)
            XCTAssertEqual(Told.asked.value.filter { $0.hasPrefix("POST") }, ["POST /api/fs/move Photos/Phone/2026/2026-11"])
        }
    }

    // While Nasby goes through its folders

    /// It lists what it has come to so far, so a month can have a part of its photos. The rest of them were sent a second time.
    func testNothingIsComparedWhileNasbyIsLooking() async throws {
        let (backup, list) = try backupInUse()
        for isOld in [true, false] {
            var nas = NAS(Self.photos, isOld: isOld)
            nas.lists["Photos/Phone/2025/2025-07/a.heic"] = nil
            nas.has["Photos/Phone/2025/2025-07/a.heic"] = nil
            nas.isLooking = true
            let there = client(to: nas), words = await why { try await backup.compareAgain(on: there, months: Self.months) }
            XCTAssertEqual(words, "Nasby is looking through its folders right now, and may not list everything that's there yet. Photos that are there could be sent twice, "
                           + "so nothing was changed. Try again in a few minutes.")
            XCTAssertEqual(try String(contentsOf: list, encoding: .utf8), Self.sent)
            XCTAssertEqual(Told.asked.value.last, "GET /api/stats", "Asked last: what's listed by then may have been a part. And an old one looks again when it's asked about a folder")
        }
        let there = client(to: NAS(Self.photos)), words = await why { try await backup.compareAgain(on: there, months: Self.months) }
        XCTAssertNil(words, "It's done")
        XCTAssertEqual(try String(contentsOf: list, encoding: .utf8), "")
    }

    /// Of what isn't listed at all nothing is listed in part. And an account that's kept to some folders isn't told what Nasby is doing.
    func testLookingIsNoReasonToStopWhereNothingIsListedOrToldOfIt() async throws {
        var nas = NAS()
        nas.isLooking = true
        var month = try await PhotoBackup.unlisted(Self.months, on: client(to: nas))
        XCTAssertNil(month)
        nas = NAS(Self.photos)
        (nas.isLooking, nas.tells) = (true, false)
        month = try await PhotoBackup.unlisted(Self.months, on: client(to: nas))
        XCTAssertNil(month)
    }

    // Deleted on the NAS, but not in Nasby

    /// Whether the photo of this name and size that was taken in a month is taken for there, as the backup goes about it.
    private func isThere(_ name: String, _ size: Int64, in month: String = "Photos/Phone/2026/2026-12", on nas: NAS) async throws -> Bool {
        let there = client(to: nas), listing = try await PhotoBackup.listing(of: month, in: "Photos/Phone", hasSent: false, on: there)
        Told.asked.value = []
        return try await PhotoBackup.isThere(PhotoBackup.alike(listing, name, size), on: there)
    }

    /// Nasby lists them until it has looked through its folders again. They counted as sent, and never were again.
    func testAPhotoThatWasDeletedOutsideNasbyIsntTakenForThere() async throws {
        let month = "Photos/Phone/2026/2026-12"
        for isOld in [true, false] {
            var nas = NAS(["\(month)/c.heic": 30, "\(month)/c (2).heic": 31, "\(month)/c (3).heic": 30, "\(month)/tiny.png": 1], isOld: isOld)
            var there = try await isThere("c.heic", 30, on: nas)
            XCTAssertTrue(there)
            XCTAssertEqual(Told.asked.value.count, 1, "one that's there is enough")
            XCTAssertTrue(Told.asked.value.allSatisfy { $0.hasSuffix("bytes=1-1") }, "a byte of it is enough: \(Told.asked.value)")
            nas.has["\(month)/c.heic"] = nil
            there = try await isThere("c.heic", 30, on: nas)
            XCTAssertTrue(there, "it's there under another number")
            nas.has["\(month)/c (3).heic"] = nil
            there = try await isThere("c.heic", 30, on: nas)
            XCTAssertFalse(there)
            there = try await isThere("c.heic", 31, on: nas)
            XCTAssertTrue(there, "the other photo of that name")
            nas.has["\(month)/c (2).heic"] = 32
            there = try await isThere("c.heic", 31, on: nas)
            XCTAssertFalse(there, "somebody has put another one in its place")
            there = try await isThere("tiny.png", 1, on: nas)
            XCTAssertTrue(there)
            there = try await isThere("d.heic", 30, on: nas)
            XCTAssertFalse(there)
            XCTAssertEqual(Told.asked.value, [], "it isn't listed, so there's nothing to ask about")
        }
        // Just sent: the NAS has said so
        let there = try await PhotoBackup.isThere([.init(size: 30)], on: client(to: NAS()))
        XCTAssertTrue(there)
        XCTAssertEqual(Told.asked.value, [])
    }

    /// Only a NAS that says it isn't there has said that. One that's away is asked again later.
    func testANoToOpeningAPhotoDoesntMeanItWasDeleted() async throws {
        var nas = NAS(Self.photos)
        for status in [403, 500] {
            nas.refuses = status
            let there = try await isThere("c.heic", 30, on: nas)
            XCTAssertTrue(there, "\(status)")
        }
        nas.refuses = 401
        do {
            _ = try await isThere("c.heic", 30, on: nas)
            XCTFail("signed out")
        } catch APIError.notSignedIn {}
        let away = client(to: nas)
        Told.nas.value = nil
        do {
            _ = try await PhotoBackup.isThere([.init(size: 30, id: 2)], on: away)
            XCTFail("it doesn't answer")
        } catch APIError.unreachable {}
    }

    /// Nasby goes on listing what's on a drive that isn't connected. None of it is to be sent to the empty folder that the drive has left.
    func testPhotosOnADriveThatIsntConnectedArentSentAgain() async throws {
        let (backup, list) = try backupInUse()
        for isOld in [true, false] {
            var nas = NAS(Self.photos, isOld: isOld)
            var isAway = try await PhotoBackup.isAway("Photos/Phone", on: client(to: nas))
            XCTAssertFalse(isAway)
            nas.has["Photos/Phone/2026/2026-12/c.heic"] = nil
            nas.has["Photos/Phone/2026/2026-11/b.heic"] = nil
            isAway = try await PhotoBackup.isAway("Photos/Phone", on: client(to: nas))
            XCTAssertFalse(isAway, "somebody has deleted a year")
            nas.has = [:]
            isAway = try await PhotoBackup.isAway("Photos/Phone", on: client(to: nas))
            XCTAssertTrue(isAway)

            let there = client(to: nas), words = await why { try await backup.compareAgain(on: there, months: Self.months) }
            XCTAssertEqual(words, "Nasby lists photos in Photos/Phone, but none of them are there right now. They may be on a drive that isn't connected. They could be sent twice, "
                           + "so nothing was changed. If they were deleted, try again once Nasby has looked through its folders.")
            XCTAssertEqual(try String(contentsOf: list, encoding: .utf8), Self.sent)
            nas.isElsewhere = true
            isAway = try await PhotoBackup.isAway("Photos/Phone", on: client(to: nas))
            XCTAssertFalse(isAway, "it isn't for this account to know")
            (nas.lists, nas.isElsewhere) = ([:], false)
            isAway = try await PhotoBackup.isAway("Photos/Phone", on: client(to: nas))
            XCTAssertFalse(isAway, "Nasby has looked by now, and lists nothing")
        }
    }

    /// The NAS gives the second one a number. The first one stays in the list of what's there, or it would be sent again.
    func testAPhotoThatIsSentDoesntHideAnotherOneOfItsName() {
        var there = ["a.heic": PhotoBackup.Listed(size: 10, id: 1), "a (2).heic": PhotoBackup.Listed(size: 20, id: 2), "b": PhotoBackup.Listed(size: 40, id: 4)]
        for (name, size) in [("a.heic", 30), ("b", 50), ("c.heic", 60)] as [(String, Int64)] { there = PhotoBackup.adding(name, size, to: there) }
        XCTAssertEqual(there, ["a.heic": .init(size: 10, id: 1), "a (2).heic": .init(size: 20, id: 2), "a (3).heic": .init(size: 30),
                               "b": .init(size: 40, id: 4), "b (2)": .init(size: 50), "c.heic": .init(size: 60)])
        for size in [10, 20, 30] as [Int64] { XCTAssertEqual(PhotoBackup.alike(there, "a.heic", size).map(\.size), [size]) }
    }
}
