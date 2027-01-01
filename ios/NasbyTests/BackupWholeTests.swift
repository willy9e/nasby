import CryptoKit
import Photos
import XCTest
@testable import Nasby

/// The photo backup with a NAS that takes whole photos in pieces: what's asked, what's sent, and what becomes of it when something stops.
@MainActor
final class BackupWholeTests: XCTestCase {
    // A NAS that goes by the plan, with small pieces

    private struct NAS: Sendable {
        struct Part: Codable, Sendable, Equatable { var kind: String, name: String, size: Int, hash: String, sha256: String }
        struct Photo: Codable, Sendable, Equatable { var id: String, taken: String?, parts: [Part] }
        struct Question: Codable, Sendable { var folder: String, pattern: String, device: String, again: Bool, photos: [Photo] }

        /// Where it is. Each test has one of its own: what an earlier one left running still asks now and then.
        var address = URL(string: "http://nas.test:8484")!
        var isWhole = true
        var piece = 1000
        /// What it has, by the SHA-256.
        var has: Set<String> = []
        /// On their way: the photo, and the pieces that came, as "raw/0".
        var open: [String: Photo] = [:]
        var came: [String: [String: Data]] = [:]
        /// What it says of a photo instead: "later" or "no", so many times.
        var says: [String: (state: String, why: String, times: Int)] = [:]
        /// How many more pieces it takes. After that it's gone.
        var takes = Int.max
        /// What it says to a piece, once each.
        var refuses: [(status: Int, why: String)] = []
        /// It has put the photo in its place, and that's never heard.
        var losesLastAnswer = false
        /// It takes longer over the last piece than it lets the iPhone wait.
        var checksSlowly = false
        /// What it says to a piece that came isn't heard yet, while it's known already that others got lost.
        var isUnheard = false
        /// The folder that photos were sent to has gone.
        var isGone = false
        /// It was renamed on the NAS's drive, and Nasby hasn't looked through its folders since: it lists what was there.
        var isRenamed = false
        /// Its drive isn't there just now.
        var isUnplugged = false
        var isAway = false
        var questions: [Question] = []
        var puts: [String] = []
        var whole: [String] = []
    }

    private final class Told: URLProtocol {
        static let nas = Locked(NAS())

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() { say = nil }

        override func startLoading() {
            let body = sent()
            let answer = Self.answer(request, body, &Self.nas.value)
            guard let answer, let url = request.url, let http = HTTPURLResponse(url: url, statusCode: answer.0, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else {
                client?.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost))
                return
            }
            say = { [self] in
                client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
                client?.urlProtocol(self, didLoad: Data(answer.1.utf8))
                client?.urlProtocolDidFinishLoading(self)
            }
            sayIt()
        }

        private var say: (() -> Void)?
        @objc private func sayIt() {
            if request.httpMethod == "PUT", Self.nas.value.isUnheard { return perform(#selector(sayIt), with: nil, afterDelay: 0.02) }
            say?()
            say = nil
        }

        private static func answer(_ request: URLRequest, _ body: Data, _ nas: inout NAS) -> (Int, String)? {
            func text(_ what: [String: Any]) -> String { String(decoding: (try? JSONSerialization.data(withJSONObject: what)) ?? Data(), as: UTF8.self) }
            guard let url = request.url, url.host() == nas.address.host(), !nas.isAway else { return nil }
            let path = url.path, method = request.httpMethod ?? "GET"
            let folder = URLComponents(string: url.absoluteString)?.queryItems?.first { $0.name == "path" }?.value ?? ""
            switch (method, path) {
            case (_, "/api/health"): return (200, #"{"ok": true, "version": "0.47.0"}"#)
            case (_, "/api/browse"):
                let year = nas.isGone || folder != "Photos/Phone" ? [] : [["name": "2026", "files": 0, "bytes": 0, "mtime": NSNull(), "locked": false]]
                return (200, text(["path": folder, "folders": year, "files": [], "missing": nas.isGone]))
            case (_, "/api/fs/folder"): return (200, #"{"path": "x"}"#)
            case (_, "/api/fs/move") where !nas.isGone && !nas.isRenamed: return (200, #"{"moved": 0, "errors": []}"#)
            case (_, "/api/fs/move"): return (400, #"{"detail": "Move into an existing folder"}"#)
            case (_, "/api/fs/upload"):
                nas.whole.append(URLComponents(string: url.absoluteString)?.queryItems?.first { $0.name == "name" }?.value ?? "")
                return (200, #"{"path": "x", "bytes": \#(body.count)}"#)
            case ("POST", "/api/photos/backup") where nas.isWhole:
                guard let asked = try? JSONDecoder().decode(NAS.Question.self, from: body) else { return (400, #"{"detail": "Every photo needs its parts"}"#) }
                if asked.folder.isEmpty { return (400, #"{"detail": "Pick a folder for the photos"}"#) }
                nas.questions.append(asked)
                // Word for word what the server answers (tests/test_photo_backup.py)
                if nas.isUnplugged { return (409, #"{"detail": "The drive Photos isn't connected", "gone": false}"#) }
                if asked.folder == "Photos/Phone" {
                    if nas.isGone || nas.isRenamed, !asked.again {
                        return (409, #"{"detail": "The photos that were sent to Photos/Phone aren't there any more. The folder may have been moved or emptied, or its drive isn't connected.", "gone": true}"#)
                    }
                    (nas.isGone, nas.isRenamed) = (false, false)
                }
                return (200, text(["piece": nas.piece, "photos": asked.photos.map { said(of: $0, &nas) }]))
            case ("DELETE", _):
                nas.open[url.lastPathComponent] = nil
                nas.came[url.lastPathComponent] = nil
                return (200, #"{"ok": true}"#)
            case ("PUT", _) where nas.isWhole:
                let way = path.split(separator: "/").map(String.init).suffix(3), send = way.first ?? "", piece = way.suffix(2).joined(separator: "/")
                nas.takes -= 1
                nas.isAway = nas.takes == 0
                nas.puts.append(piece)
                if !nas.refuses.isEmpty {
                    let no = nas.refuses.removeFirst()
                    return (no.status, text(["detail": no.why]))
                }
                guard let photo = nas.open[send] else { return (404, #"{"detail": "Nobody is waiting for that. Ask again what's missing"}"#) }
                nas.came[send, default: [:]][piece] = body
                let left = missing(photo, send, nas).reduce(0) { $0 + $1.missing.count }
                guard left == 0 else { return (200, #"{"left": \#(left), "done": false}"#) }
                for part in photo.parts {
                    let all = pieces(part, nas).reduce(Data()) { $0 + (nas.came[send]?["\(part.kind)/\($1)"] ?? Data()) }
                    let sha = SHA256.hash(data: all).map { String(format: "%02x", $0) }.joined()
                    guard sha == part.sha256, all.count == part.size else {
                        nas.came[send] = [:]
                        return (200, #"{"left": 1, "done": false}"#)
                    }
                    nas.has.insert(sha)
                }
                (nas.open[send], nas.came[send]) = (nil, nil)
                if nas.checksSlowly { return (200, #"{"left": 0, "done": false}"#) }
                if nas.losesLastAnswer {
                    nas.losesLastAnswer = false
                    return nil
                }
                return (200, #"{"left": 0, "done": true, "items": [1], "path": "Photos/Phone/2026/2026-12/IMG_0001.HEIC"}"#)
            default: return (404, #"{"detail": "Not Found"}"#)
            }
        }

        private static func pieces(_ part: NAS.Part, _ nas: NAS) -> Range<Int> { 0..<(part.size + nas.piece - 1) / nas.piece }
        private static func missing(_ photo: NAS.Photo, _ send: String, _ nas: NAS) -> [(kind: String, missing: [Int])] {
            photo.parts.map { part in (part.kind, pieces(part, nas).filter { nas.came[send]?["\(part.kind)/\($0)"] == nil }) }.filter { !$0.missing.isEmpty }
        }
        private static func said(of photo: NAS.Photo, _ nas: inout NAS) -> [String: Any] {
            if let no = nas.says[photo.id], no.times > 0 {
                nas.says[photo.id]?.times -= 1
                return ["id": photo.id, "state": no.state, "why": no.why]
            }
            var rest = photo
            rest.parts.removeAll { nas.has.contains($0.sha256) }
            if rest.parts.isEmpty { return ["id": photo.id, "state": "there"] }
            let send = nas.open.first { $0.value == rest }?.key ?? "s-\(photo.id.prefix(1))-\(nas.questions.count)"
            nas.open[send] = rest
            return ["id": photo.id, "state": "send", "send": send, "parts": missing(rest, send, nas).map { ["kind": $0.kind, "missing": $0.missing] as [String: Any] }]
        }

        private func sent() -> Data {
            guard let stream = request.httpBodyStream else { return request.httpBody ?? Data() }
            stream.open()
            defer { stream.close() }
            var body = Data(), some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { body.append(contentsOf: some[..<n]) }
            return body
        }
    }

    // An iPhone with these photos

    private struct Fake: Sendable {
        var changed: Int64 = 1
        var files: [PhotoPart: Data]
        var error: NSError?
        var isInCloud = false
        var isEdited: Bool { files[.edit] != nil }
    }
    /// What the library has, and what was read of it.
    private final class Phone: Sendable {
        let photos = Locked<[String: Fake]>([:])
        let read = Locked<[String]>([])
        let lostAlbums = Locked(0)
        /// Somebody edits each one while it's read, so many times.
        let edits = Locked(0)

        var library: BackupLibrary {
            BackupLibrary(access: { .authorized }, each: { _, _, see in
                for (id, photo) in self.photos.value.sorted(by: { $0.key < $1.key }) {
                    see(.init(id: id, changed: photo.changed, isLive: photo.files[.motion] != nil, isEdited: { photo.isEdited }, hasRAW: { photo.files[.raw] != nil }))
                }
                return self.lostAlbums.value
            }, photo: { id in
                guard let photo = self.photos.value[id] else { return nil }
                let names: [PhotoPart: String] = [.photo: "IMG_0001.HEIC", .motion: "IMG_0001.MOV", .raw: "IMG_0001.DNG", .edit: "FullSizeRender.heic", .editMotion: "FullSizeRender.mov"]
                return .init(id: id, taken: Date(timeIntervalSince1970: 1_798_000_000), state: .init(changed: photo.changed, isEdited: photo.isEdited),
                             sources: PhotoPart.allCases.compactMap { kind in
                    photo.files[kind].map { data in
                        .init(kind: kind, name: names[kind] ?? "") { network, take in
                            if photo.isInCloud, !network { throw PHPhotosError(.networkAccessRequired) }
                            self.read.value.append("\(id) \(kind.rawValue)")
                            if let error = photo.error { throw error }
                            if self.edits.value > 0 {
                                self.edits.value -= 1
                                self.photos.value[id]?.changed += 1
                            }
                            // As iOS gives them, in lots that have nothing to do with the pieces
                            for at in stride(from: 0, to: data.count, by: 377) { try take(data[at..<min(at + 377, data.count)]) }
                        }
                    }
                })
            })
        }
    }

    private static func some(_ count: Int, _ seed: Int) -> Data { Data((0..<count).map { UInt8(truncatingIfNeeded: ($0 &* 31 &+ seed) % 251) }) }
    private static let live: [PhotoPart: Data] = [.photo: some(2500, 1), .motion: some(3300, 2), .raw: some(1000, 3), .edit: some(1700, 4), .editMotion: some(10, 5)]

    private let phone = Phone()
    private var suite = "", nasID = "", copies = URL(fileURLWithPath: "/")
    private var defaults: UserDefaults { UserDefaults(suiteName: suite)! }
    private var who: String { nasID + " owner" }
    private var list: URL { URL.applicationSupportDirectory.appendingPathComponent(PhotoBackup.listName(nas: nasID, folder: "Photos/Phone")) }
    private var lines: [String] { ((try? String(contentsOf: list, encoding: .utf8)) ?? "").split(separator: "\n").map(String.init) }

    override func setUp() async throws {
        nasID = "Whole-" + UUID().uuidString
        suite = "backup-" + nasID
        copies = FileManager.default.temporaryDirectory.appendingPathComponent(nasID, isDirectory: true)
        try FileManager.default.createDirectory(at: .applicationSupportDirectory, withIntermediateDirectories: true)
        Told.nas.value = NAS(address: URL(string: "http://\(nasID.lowercased()).test:8484")!)
        defaults.set(Told.nas.value.address.absoluteString, forKey: Session.addressKey)
    }

    override func tearDown() async throws {
        UserDefaults.standard.removePersistentDomain(forName: suite)
        for file in [list, copies] { try? FileManager.default.removeItem(at: file) }
    }

    /// The app, started. `isOn` nil: as it was left.
    private func start(_ change: (inout PhotoBackup.Choice) -> Void = { _ in }) -> PhotoBackup {
        var choice = PhotoBackup.Choices(defaults: defaults)[who]
        (choice.isOn, choice.folder) = (true, "Photos/Phone")
        change(&choice)
        _ = PhotoBackup.Choices(defaults: defaults).belong(to: who, by: "one")
        PhotoBackup.Choices(defaults: defaults)[who] = choice
        let setup = { () -> URLSessionConfiguration in
            let c = NasbyClient.configuration()
            c.protocolClasses = [Told.self]
            return c
        }
        let backup = PhotoBackup(.init(library: phone.library, defaults: defaults, token: { "one" }, client: { NasbyClient(base: $0, token: $1, session: URLSession(configuration: setup())) },
                                       session: setup, copies: copies))
        backup.wake()
        return backup
    }

    private func wait(_ backup: PhotoBackup, _ line: UInt = #line, for isSo: (PhotoBackup.Status) -> Bool) async {
        for _ in 0..<750 where !isSo(backup.status) { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertTrue(isSo(backup.status), "It stays at \(backup.status)", line: line)
    }

    /// A look through the library, until it's over.
    private func lookAgain(_ backup: PhotoBackup, _ line: UInt = #line) async {
        let before = Told.nas.value.questions.count
        backup.look()
        await wait(backup, line) { $0 == .upToDate && Told.nas.value.questions.count > before }
    }

    /// The copies of pieces that are on the iPhone.
    private var pieces: [String] { left.filter { $0.contains("photo-") } }
    private var left: [String] { ((try? FileManager.default.subpathsOfDirectory(atPath: copies.path)) ?? []).sorted() }
    private var isAllThere: Bool {
        phone.photos.value.values.allSatisfy { $0.files.values.allSatisfy { data in Told.nas.value.has.contains(SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()) } }
    }

    // Sending

    func testAPhotoGoesWholeAndIsReadNoMoreThanItHasTo() async {
        Told.nas.value.piece = 64 << 20
        phone.photos.value = ["A/L0/001": Fake(changed: 7, files: Self.live), "B/L0/001": Fake(changed: 8, files: [.photo: Self.some(900, 9)])]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertTrue(isAllThere)
        XCTAssertTrue(backup.isWhole)
        XCTAssertEqual(phone.read.value.count, 6, "each file once: \(phone.read.value)")
        XCTAssertEqual(Set(lines), ["A/L0/001\t7\te\th", "B/L0/001\t8\t-\th"])
        XCTAssertEqual(left, [], "no copy stays on the iPhone")
        XCTAssertEqual(backup.progress, .init(there: 2, of: 2))
        XCTAssertEqual(backup.sent, 2)
        let asked = Told.nas.value.questions.flatMap(\.photos).first { $0.id == "A/L0/001" }
        XCTAssertEqual(asked?.parts.map(\.kind), ["photo", "motion", "raw", "edit", "edit_motion"])
        XCTAssertEqual(asked?.parts.map(\.name), ["IMG_0001.HEIC", "IMG_0001.MOV", "IMG_0001.DNG", "FullSizeRender.heic", "FullSizeRender.mov"])

        let before = Told.nas.value.questions.count
        await lookAgain(backup)
        XCTAssertEqual(Told.nas.value.questions[before...].flatMap(\.photos), [], "it isn't asked about what's on the list")
    }

    func testPiecesAreAsBigAsTheNASWantsThem() async {
        phone.photos.value = ["A/L0/001": Fake(files: Self.live)]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertTrue(isAllThere)
        XCTAssertEqual(Set(Told.nas.value.puts), ["photo/0", "photo/1", "photo/2", "motion/0", "motion/1", "motion/2", "motion/3", "raw/0", "edit/0", "edit/1", "edit_motion/0"])
        XCTAssertEqual(left, [])
        phone.photos.value["B/L0/001"] = Fake(files: [.photo: Self.some(5000, 9)])
        phone.read.value = []
        backup.look()
        await wait(backup) { _ in isAllThere && backup.status == .upToDate }
        XCTAssertEqual(phone.read.value, ["B/L0/001 photo"])
    }

    func testWhatTheNASHasIsntSent() async {
        phone.photos.value = ["A/L0/001": Fake(changed: 3, files: Self.live)]
        Told.nas.value.has = Set(Self.live.values.map { SHA256.hash(data: $0).map { String(format: "%02x", $0) }.joined() })
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertEqual(Told.nas.value.puts, [])
        XCTAssertEqual(lines, ["A/L0/001\t3\te\t-"], "and it says nothing about the backup's folder")
        XCTAssertEqual(left, [])
        XCTAssertEqual(backup.sent, 0)
        // The folder was never made. That's no folder that has gone
        Told.nas.value.isGone = false
        await lookAgain(backup)
    }

    /// The app is closed in the middle of a film, or the NAS is.
    func testItGoesOnWithThePiecesThatAreMissing() async {
        Told.nas.value.piece = 1000
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(9500, 1)])]
        Told.nas.value.takes = 4
        var backup: PhotoBackup? = start()
        await wait(backup!) { if case .away = $0 { true } else { false } }
        XCTAssertEqual(lines, [], "it's on no list before the NAS has all of it")
        // It's away as soon as one got lost, and may hear only then of some that came
        await wait(backup!) { _ in pieces.count <= 6 }
        XCTAssertEqual(pieces.count, 6, "what has arrived isn't kept here: \(left)")
        let first = Set(Told.nas.value.puts)
        XCTAssertEqual(first.count, 4)
        backup?.isOn = false
        backup = nil

        (Told.nas.value.isAway, Told.nas.value.takes, Told.nas.value.puts, phone.read.value) = (false, .max, [], [])
        let again = start()
        await wait(again) { $0 == .upToDate }
        XCTAssertEqual(Set(Told.nas.value.puts), Set((0..<10).map { "photo/\($0)" }).subtracting(first))
        XCTAssertEqual(phone.read.value, [], "it isn't read again either")
        XCTAssertTrue(isAllThere)
        XCTAssertEqual(left, [])

        // iOS has cleared the copies meanwhile: only what's missing is copied again
        phone.photos.value["B/L0/001"] = Fake(files: [.photo: Self.some(9500, 2)])
        (Told.nas.value.takes, Told.nas.value.puts) = (3, [])
        again.look()
        await wait(again) { if case .away = $0 { true } else { false } }
        for file in left where file.contains("photo-") { try? FileManager.default.removeItem(at: copies.appendingPathComponent(file)) }
        let second = Set(Told.nas.value.puts)
        (Told.nas.value.isAway, Told.nas.value.takes, Told.nas.value.puts) = (false, .max, [])
        again.look()
        await wait(again) { $0 == .upToDate }
        XCTAssertEqual(Set(Told.nas.value.puts).intersection(second), [])
        XCTAssertTrue(isAllThere)
    }

    /// The NAS has some of it, and the app hears only that the rest got lost: first it's away, and then come the answers.
    func testWhatArrivedGoesAlsoWhenThatIsHeardLate() async {
        for isClosed in [false, true] {
            phone.photos.value[isClosed ? "B/L0/001" : "A/L0/001"] = Fake(files: [.photo: Self.some(9500, isClosed ? 2 : 1)])
            (Told.nas.value.isUnheard, Told.nas.value.takes, Told.nas.value.puts) = (true, 4, [])
            var backup: PhotoBackup? = start()
            await wait(backup!) { if case .away = $0 { true } else { false } }
            XCTAssertEqual(pieces.count, 10, "nothing was heard yet of those that came")
            let first = Set(Told.nas.value.puts)
            if !isClosed {
                Told.nas.value.isUnheard = false
                await wait(backup!) { _ in pieces.count <= 6 }
                XCTAssertEqual(pieces.count, 6, "what has arrived isn't kept here: \(left)")
            }
            // Closed before it heard: the next one asks the NAS, and goes by that
            backup?.isOn = false
            backup = nil
            (Told.nas.value.isUnheard, Told.nas.value.isAway, Told.nas.value.takes, Told.nas.value.puts) = (false, false, .max, [])
            let again = start()
            await wait(again) { $0 == .upToDate }
            XCTAssertEqual(Told.nas.value.puts.sorted(), Set((0..<10).map { "photo/\($0)" }).subtracting(first).sorted(), "none goes twice")
            XCTAssertTrue(isAllThere)
            XCTAssertEqual(left, [])
            again.isOn = false
        }
    }

    /// What the tests before this one left running still asks now and then. That isn't to change what this one's NAS has heard or says.
    func testANASOfAnotherTestIsAnotherOne() async {
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        let earlier = NasbyClient(base: URL(string: "http://earlier.test:8484")!, token: "one", session: URLSession(configuration: setup))
        _ = try? await earlier.ask(.init(folder: "Photos/Phone", pattern: "", device: "", photos: []))
        XCTAssertEqual(Told.nas.value.questions.count, 0)
    }

    /// The NAS was updated meanwhile, and wants them in another size.
    func testAPhotoCutToAnotherSizeIsCutAgain() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(4500, 1)])]
        Told.nas.value.takes = 2
        let backup = start()
        await wait(backup) { if case .away = $0 { true } else { false } }
        Told.nas.value.open = [:]
        Told.nas.value.came = [:]
        (Told.nas.value.piece, Told.nas.value.isAway, Told.nas.value.takes, Told.nas.value.puts) = (700, false, .max, [])
        await lookAgain(backup)
        XCTAssertTrue(isAllThere)
        XCTAssertEqual(Set(Told.nas.value.puts), Set((0..<7).map { "photo/\($0)" }))
        XCTAssertEqual(left, [])
    }

    /// 409 is also what it says when iOS sends one piece twice. None of that is about the photo, nor a reason to stop.
    func testPiecesTurnedAwayAreNoFaultOfThePhotos() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)]), "B/L0/001": Fake(files: [.photo: Self.some(900, 2)])]
        Told.nas.value.refuses = [(409, "That piece is being sent a second time, so this one was left"), (404, "Nobody is waiting for that. Ask again what's missing"),
                                  (409, "The photo it belongs to was moved or changed meanwhile. Ask again what's missing"), (409, "That piece is being sent a second time, so this one was left")]
        let backup = start()
        await wait(backup) { if case .missed = $0 { true } else if case .stopped = $0 { true } else { $0 == .upToDate } }
        XCTAssertEqual(backup.status, .upToDate)
        XCTAssertTrue(isAllThere)
        XCTAssertEqual(backup.failures, [])
    }

    /// All of it has arrived, and that isn't enough: a wrong one has to come again.
    func testOneThatIsStillBeingCheckedIsntDone() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        Told.nas.value.checksSlowly = true
        let backup = start()
        await wait(backup) { $0 == .comparing(left: 1) }
        XCTAssertEqual(lines, [])
        Told.nas.value.says = ["A/L0/001": ("later", "", 1)]
        await wait(backup) { $0 == .upToDate }
        XCTAssertEqual(lines.count, 1)
        XCTAssertEqual(Told.nas.value.puts, ["photo/0"])
        XCTAssertEqual(left, [])
    }

    func testAnAnswerThatGotLostStoresNothingTwice() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        Told.nas.value.losesLastAnswer = true
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertEqual(Told.nas.value.puts, ["photo/0"])
        XCTAssertEqual(lines.count, 1)
        XCTAssertEqual(backup.failures, [])
    }

    /// The NAS is still comparing a film with one that's there.
    func testLaterIsAskedAgain() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        Told.nas.value.says = ["A/L0/001": ("later", "", 1)]
        Told.nas.value.has = [SHA256.hash(data: Self.some(900, 1)).map { String(format: "%02x", $0) }.joined()]
        let backup = start()
        await wait(backup) { $0 == .comparing(left: 1) }
        XCTAssertEqual(left.filter { $0.contains("photo-") }, [], "the copy doesn't wait along")
        await wait(backup) { $0 == .upToDate }
        XCTAssertEqual(phone.read.value.count, 1)
    }

    /// Whoever waits for its pieces has given up on it, say after a week.
    func testAPieceThatNobodyWaitsForIsAskedAboutAgain() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(4500, 1)])]
        Told.nas.value.refuses = [(404, "Nobody is waiting for that. Ask again what's missing")]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertTrue(isAllThere)
        XCTAssertEqual(backup.failures, [])
    }

    func testAPhotoEditedWhileItIsReadIsReadAgain() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        phone.edits.value = 1
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertEqual(lines, ["A/L0/001\t2\t-\th"])
        // And one that never comes to rest is no reason to go on for ever
        phone.photos.value["B/L0/001"] = Fake(files: [.photo: Self.some(900, 2)])
        phone.edits.value = 100
        backup.look()
        await wait(backup) { if case .missed(1, _) = $0 { true } else { false } }
        XCTAssertEqual(left, [])
    }

    // What couldn't be sent

    func testWhatCouldntBeSentIsListedAndCanBeTriedOrLeftOut() async throws {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)]), "B/L0/001": Fake(files: [.photo: Self.some(900, 2)])]
        Told.nas.value.says = ["A/L0/001": ("no", "There's no room for it on the NAS", 2)]
        var backup = start()
        await wait(backup) { $0 == .missed(1, why: "There's no room for it on the NAS") }
        XCTAssertEqual(backup.failures.map(\.id), ["A/L0/001"])
        XCTAssertEqual(backup.failures.first?.name, "IMG_0001.HEIC")
        XCTAssertEqual(backup.failures.first?.why, "There's no room for it on the NAS")
        XCTAssertEqual(backup.progress, .init(there: 1, of: 2))
        XCTAssertEqual(left.filter { $0.contains("photo-") }, [], "its copy doesn't take room meanwhile")

        backup.leaveOut("A/L0/001")
        await wait(backup) { $0 == .upToDate }
        XCTAssertEqual(backup.failures, [])
        XCTAssertEqual(backup.leftOut.map(\.name), ["IMG_0001.HEIC"])
        XCTAssertEqual(backup.progress, .init(there: 1, of: 1))
        backup.isOn = false
        backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertFalse(isAllThere, "it's still left out in an app that was started again")
        backup.takeBack("A/L0/001")
        await wait(backup) { _ in isAllThere && backup.status == .upToDate }
        XCTAssertEqual(backup.leftOut, [])

        Told.nas.value.says = ["C/L0/001": ("no", "It's empty", 2)]
        phone.photos.value["C/L0/001"] = Fake(files: [.photo: Self.some(900, 3)])
        backup.look()
        await wait(backup) { $0 == .missed(1, why: "It's empty") }
        phone.read.value = []
        backup.tryAgain("C/L0/001")
        await wait(backup) { $0 == .upToDate }
        XCTAssertEqual(backup.failures, [])
        XCTAssertTrue(isAllThere)
    }

    func testAPieceTooLargeForWhatsOnTheWay() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(4500, 1)]), "B/L0/001": Fake(files: [.photo: Self.some(100, 2)])]
        Told.nas.value.refuses = [(413, "That file is bigger than this drive can take")]
        let backup = start()
        await wait(backup) { if case .missed(1, _) = $0 { true } else { false } }
        XCTAssertEqual(backup.failures.count, 1)
        backup.tryAgain()
        await wait(backup) { $0 == .upToDate }
        XCTAssertTrue(isAllThere)
    }

    func testNoRoomOnTheIPhone() async {
        let full = NSError(domain: PHPhotosErrorDomain, code: -1, userInfo: [NSUnderlyingErrorKey: NSError(domain: NSCocoaErrorDomain, code: NSFileWriteOutOfSpaceError)])
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)], error: full), "B/L0/001": Fake(files: [.photo: Self.some(900, 2)])]
        let backup = start()
        await wait(backup) { if case .missed(1, _) = $0 { true } else { false } }
        XCTAssertEqual(backup.failures.map(\.id), ["A/L0/001"])
        XCTAssertEqual(left, [])
    }

    // Over what it goes

    func testAPhotoInICloudWaitsForWiFiOrForAYes() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)], isInCloud: true)]
        let backup = start()
        backup.nowOn(costly: true)
        await wait(backup) { $0 == .waitingForWiFi(left: 1) || $0 == .upToDate }
        // iOS says once which network this is, and that may have come after
        Told.nas.value.has = []
        phone.photos.value["B/L0/001"] = Fake(files: [.photo: Self.some(900, 2)], isInCloud: true)
        try? await Task.sleep(for: .milliseconds(300))
        backup.nowOn(costly: true)
        backup.look()
        await wait(backup) { if case .waitingForWiFi = $0 { true } else { false } }
        XCTAssertFalse(phone.read.value.contains("B/L0/001 photo"))
        backup.useMobileDataOnce()
        XCTAssertTrue(backup.isOnMobileDataOnce)
        await wait(backup) { $0 == .upToDate }
        XCTAssertTrue(phone.read.value.contains("B/L0/001 photo"))
        XCTAssertFalse(backup.isOnMobileDataOnce, "that was for this time")
        XCTAssertFalse(backup.mobileData)
    }

    func testHowFarAPhotoIs() async throws {
        Told.nas.value.piece = 1000
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        let folder = copies.appendingPathComponent("copy", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        // Two of four pieces have arrived, and their copies are gone
        for (n, size) in [(2, 1000), (3, 500)] { try Self.some(size, n).write(to: folder.appendingPathComponent("photo-\(n)")) }
        func ticket(_ n: Int, _ size: Int64, of id: String = "A") -> String {
            PhotoBackup.Ticket(asset: id, file: "photo-\(n)", folder: "Photos/Phone", name: "a.mov", size: size, list: list.lastPathComponent,
                               piece: .init(place: "copy", turn: "t", state: .init(changed: 1, isEdited: false), whole: 3500)).text
        }
        backup.going(ticket(2, 1000), 400)
        XCTAssertEqual(backup.progress.now, .init(asset: "A", name: "a.mov", bytes: 2400, of: 3500))
        backup.going(ticket(3, 500), 500)
        XCTAssertEqual(backup.progress.now?.bytes, 2900)
        backup.going(ticket(3, 500, of: "B"), 100)
        XCTAssertEqual(backup.progress.now?.asset, "A", "it doesn't go back and forth between two")
        backup.going(ticket(1, 1000), 1000)
        XCTAssertEqual(backup.progress.now?.bytes, 2900, "heard of too late")
    }

    // The list

    /// From today's list: the ones with more to them are asked about again, once.
    func testTheListOfAnEarlierVersionIsTakenOver() async throws {
        try Data("A/L0/001\nB/L0/001\nC/L0/001\n".utf8).write(to: list)
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)]), "B/L0/001": Fake(files: [.photo: Self.some(900, 2), .motion: Self.some(900, 3)]),
                              "C/L0/001": Fake(files: [.photo: Self.some(900, 4), .raw: Self.some(900, 5)])]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertEqual(Set(Told.nas.value.questions.flatMap(\.photos).map(\.id)), ["B/L0/001", "C/L0/001"])
        XCTAssertEqual(lines.prefix(3), ["A/L0/001", "B/L0/001", "C/L0/001"], "nothing is taken off it")
        XCTAssertEqual(Set(lines.dropFirst(3)), ["A/L0/001\t1\t-\th", "B/L0/001\t1\t-\th", "C/L0/001\t1\t-\th"])
        let before = Told.nas.value.questions.count
        await lookAgain(backup)
        XCTAssertEqual(Told.nas.value.questions[before...].flatMap(\.photos), [])

        // One that's edited later
        phone.photos.value["A/L0/001"] = Fake(changed: 5, files: [.photo: Self.some(900, 1), .edit: Self.some(900, 6)])
        // and one that only got a heart
        phone.photos.value["B/L0/001"]?.changed = 6
        backup.look()
        await wait(backup) { _ in isAllThere && backup.status == .upToDate }
        XCTAssertEqual(Set(Told.nas.value.questions[before...].flatMap(\.photos).map(\.id)), ["A/L0/001"])
        XCTAssertEqual(Set(lines.suffix(2)), ["A/L0/001\t5\te\th", "B/L0/001\t6\t-\th"])
    }

    func testABrokenListCostsAsLittleAsItCan() {
        let good = "A\t5\te\th\nB\nC\t6\t-\t-\n"
        XCTAssertEqual(BackupSent.read(Data(good.utf8)), ["A": .init(state: .init(changed: 5, isEdited: true)), "B": .init(), "C": .init(state: .init(changed: 6, isEdited: false), isHere: false)])
        XCTAssertEqual(BackupSent.read(Data("A\t5\te\th\nB\t7".utf8))["B"], .init(), "cut off in the middle: what's more to it is asked about again")
        XCTAssertEqual(BackupSent.read(Data("A\n".utf8) + Data([0xff, 0xfe, 0x0a]) + Data("B\n".utf8)).keys.filter { "AB".contains($0) }.sorted(), ["A", "B"], "one that isn't text any more")
        XCTAssertEqual(BackupSent.read(Data("A\nA\t5\te\th\n".utf8))["A"]?.state?.isEdited, true, "the last one counts")
        for (id, sent) in BackupSent.read(Data(good.utf8)) { XCTAssertEqual(BackupSent.read(Data(sent.line(id).utf8)), [id: sent]) }
    }

    /// The power went out in the middle of a line.
    func testALineCutOffDoesntTakeTheNextWithIt() async throws {
        try Data("A/L0/001\t1\t-\th\nB/L0/0".utf8).write(to: list)
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)]), "B/L0/001": Fake(files: [.photo: Self.some(900, 2)])]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertEqual(lines, ["A/L0/001\t1\t-\th", "B/L0/0", "B/L0/001\t1\t-\th"])
    }

    /// Not readable isn't empty. The NAS is asked, and nothing is written over it.
    func testAListThatCantBeRead() async throws {
        try FileManager.default.createDirectory(at: list, withIntermediateDirectories: true)
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        Told.nas.value.isGone = true
        var backup = start()
        await wait(backup) { $0 == .gone }
        XCTAssertEqual(Told.nas.value.puts, [], "photos may have been sent there")
        backup.isOn = false
        Told.nas.value.isGone = false
        Told.nas.value.has = [SHA256.hash(data: Self.some(900, 1)).map { String(format: "%02x", $0) }.joined()]
        backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertEqual(Told.nas.value.puts, [])
        XCTAssertTrue((try? list.checkResourceIsReachable()) == true)
    }

    // The folder

    func testAFolderThatIsGoneIsMadeAgainOnlyWhenSomebodySaysSo() async throws {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        (Told.nas.value.isGone, Told.nas.value.has) = (true, [])
        backup.look()
        await wait(backup) { $0 == .gone }
        XCTAssertEqual(Told.nas.value.puts.count, 1)
        let client = NasbyClient(base: Told.nas.value.address, token: "one", session: { let c = NasbyClient.configuration(); c.protocolClasses = [Told.self]; return URLSession(configuration: c) }())
        try await backup.compareAgain(on: client, months: [])
        await wait(backup) { _ in isAllThere && backup.status == .upToDate }
        let again = Told.nas.value.questions.map(\.again)
        XCTAssertEqual(again.filter { $0 }.count, 1, "said once: \(again)")
        XCTAssertEqual(Told.nas.value.puts.count, 2)
    }

    private var client: NasbyClient {
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: Told.nas.value.address, token: "one", session: URLSession(configuration: setup))
    }

    /// Backed up, and then the folder is renamed on the NAS. Until Nasby has looked through its folders it still lists what was
    /// there, so only what it answers to the backup says so.
    func testAFolderThatWasRenamedIsSaidToBeGone() async throws {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        Told.nas.value.isRenamed = true
        backup.look()
        await wait(backup) { $0 == .gone }
        // While the NAS lists photos that aren't there, sending them all could send them twice
        do {
            try await backup.compareAgain(on: client, months: [])
            XCTFail("it lists what isn't there")
        } catch PhotoBackup.CantCompare.away {}
        XCTAssertEqual(Told.nas.value.questions.filter(\.again).count, 0)
        // It has looked: the folder is gone, and "Send everything again" says so with the next question
        (Told.nas.value.isRenamed, Told.nas.value.isGone, Told.nas.value.has) = (false, true, [])
        try await backup.compareAgain(on: client, months: [])
        await wait(backup) { _ in isAllThere && backup.status == .upToDate }
        XCTAssertEqual(Told.nas.value.questions.filter(\.again).count, 1)
        XCTAssertEqual(Told.nas.value.puts.count, 2)
    }

    func testAnotherFolderThatIsChosenIsNotMadeAnewAndGetsNothingItHas() async throws {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        Told.nas.value.isGone = true        // renamed, and found again by content under its new name
        backup.look()
        await wait(backup) { $0 == .gone }
        try await backup.choose("Photos/New", isGone: true, on: client, months: [])
        await wait(backup) { _ in backup.status == .upToDate && Told.nas.value.questions.last?.folder == "Photos/New" }
        XCTAssertEqual(Told.nas.value.questions.filter(\.again).count, 0)
        XCTAssertEqual(Told.nas.value.puts.count, 1, "nothing twice")
    }

    /// The same one, there again and empty: choosing it says that it's to be filled.
    func testTheSameFolderThatIsChosenAgainIsFilled() async throws {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        (Told.nas.value.isGone, Told.nas.value.has) = (true, [])
        backup.look()
        await wait(backup) { $0 == .gone }
        try await backup.choose("Photos/Phone", isGone: true, on: client, months: [])
        await wait(backup) { _ in isAllThere && backup.status == .upToDate }
        XCTAssertEqual(Told.nas.value.questions.filter(\.again).count, 1)
    }

    func testADriveThatIsAwayIsWaitedFor() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        Told.nas.value.isUnplugged = true
        phone.photos.value["B/L0/001"] = Fake(files: [.photo: Self.some(900, 2)])
        backup.look()
        await wait(backup) { $0 == .away("The drive Photos isn't connected") }
        XCTAssertEqual(Told.nas.value.puts.count, 1)
        Told.nas.value.isUnplugged = false
        backup.look()
        await wait(backup) { _ in isAllThere && backup.status == .upToDate }
        XCTAssertEqual(Told.nas.value.questions.filter(\.again).count, 0)
    }

    /// Comparing empties the list, and what the NAS has already can be anywhere on it. By that nothing was in the folder any more, and
    /// nobody would have heard that it's gone.
    func testAFolderThatGoesAfterComparingIsNoticed() async throws {
        try Data("A/L0/001\n".utf8).write(to: list)
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        Told.nas.value.has = [SHA256.hash(data: Self.some(900, 1)).map { String(format: "%02x", $0) }.joined()]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        try await backup.compareAgain(on: NasbyClient(base: Told.nas.value.address, token: "one", session: URLSession(configuration: setup)), months: [])
        await wait(backup) { _ in lines == ["A/L0/001\t1\t-\t-"] && backup.status == .upToDate }
        XCTAssertEqual(Told.nas.value.questions.filter(\.again).count, 0, "the folder is there, and nobody has said to make it again")
        let before = Told.nas.value.questions.count
        Told.nas.value.isGone = true
        backup.look()
        await wait(backup) { $0 == .gone }
        XCTAssertEqual(Told.nas.value.questions.count, before, "also on a NAS that doesn't know what was sent there")
    }

    func testAnAlbumThatWasDeletedIsSaid() async {
        phone.photos.value = ["A/L0/001": Fake(files: [.photo: Self.some(900, 1)])]
        phone.lostAlbums.value = 1
        let backup = start { $0.albums = ["one", "two"] }
        await wait(backup) { $0 == .albumGone(others: 1) }
        XCTAssertTrue(isAllThere, "the other goes on")
        XCTAssertTrue(backup.words.hasPrefix("An album you chose isn't on this"))
        XCTAssertNotNil(PhotoBackup.notice(backup.status))
        backup.albums = []
        XCTAssertEqual(backup.albums, ["one", "two"], "none at all is no choice")
    }

    /// As it was before.
    func testANASThatTakesNoWholePhotos() async {
        Told.nas.value.isWhole = false
        phone.photos.value = ["A/L0/001": Fake(files: Self.live)]
        let backup = start()
        await wait(backup) { $0 == .upToDate }
        XCTAssertFalse(backup.isWhole)
        XCTAssertEqual(Told.nas.value.whole, ["IMG_0001.HEIC"])
        XCTAssertEqual(phone.read.value, ["A/L0/001 photo"])
        XCTAssertEqual(lines, ["A/L0/001"])
        XCTAssertEqual(left, [])
        // It's updated
        Told.nas.value.isWhole = true
        backup.look()
        await wait(backup) { _ in isAllThere && backup.status == .upToDate }
        XCTAssertTrue(backup.isWhole)
    }

    // What it's made of

    func testWhatBelongsToAPhoto() {
        func parts(_ files: [(PHAssetResourceType, String, String)], isVideo: Bool = false) -> [String] {
            BackupLibrary.parts(of: files.map { .init(type: $0.0, name: $0.1, kind: $0.2) }, isVideo: isVideo).map { "\($0.kind.rawValue) \($0.name)" }
        }
        XCTAssertEqual(parts([(.adjustmentData, "Adjustments.plist", "com.apple.property-list"), (.fullSizePairedVideo, "FullSizeRender.mov", "com.apple.quicktime-movie"),
                              (.fullSizePhoto, "FullSizeRender.jpg", "public.jpeg"), (.pairedVideo, "IMG_1.MOV", "com.apple.quicktime-movie"), (.photo, "IMG_1.HEIC", "public.heic"),
                              (.adjustmentBasePhoto, "base.heic", "public.heic")]),
                       ["photo IMG_1.HEIC", "motion IMG_1.MOV", "edit FullSizeRender.jpg", "edit_motion FullSizeRender.mov"])
        XCTAssertEqual(parts([(.photo, "IMG_2.JPG", "public.jpeg"), (.alternatePhoto, "IMG_2.DNG", "com.adobe.raw-image")]), ["photo IMG_2.JPG", "raw IMG_2.DNG"])
        XCTAssertEqual(parts([(.photo, "IMG_2.DNG", "com.adobe.raw-image"), (.alternatePhoto, "IMG_2.JPG", "public.jpeg")]), ["photo IMG_2.JPG", "raw IMG_2.DNG"], "the other way round")
        XCTAssertEqual(parts([(.photo, "IMG_3.DNG", "com.adobe.raw-image")]), ["photo IMG_3.DNG"])
        XCTAssertEqual(parts([(.alternatePhoto, "IMG_3.DNG", "com.adobe.raw-image")]), ["photo IMG_3.DNG"])
        XCTAssertEqual(parts([(.fullSizePhoto, "FullSizeRender.jpg", "public.jpeg")]), ["photo FullSizeRender.jpg"])
        XCTAssertEqual(parts([(.video, "IMG_4.MOV", "com.apple.quicktime-movie"), (.fullSizeVideo, "FullSizeRender.mov", "com.apple.quicktime-movie")], isVideo: true),
                       ["video IMG_4.MOV", "edit FullSizeRender.mov"])
        XCTAssertEqual(parts([(.photo, "saved", "public.jpeg")]), ["photo saved.jpeg"])
        XCTAssertEqual(parts([]), [])
    }

    /// iOS's own library, where the simulator lets the app see it: `xcrun simctl privacy <id> grant photos <the app>`.
    func testARealLibraryIsRead() async throws {
        let library = BackupLibrary.photos
        try XCTSkipUnless([.authorized, .limited].contains(library.access()), "This simulator doesn't let the app see its photos")
        var ids: [String] = []
        XCTAssertEqual(library.each(nil, true) { ids.append($0.id) }, 0)
        XCTAssertFalse(ids.isEmpty)
        try FileManager.default.createDirectory(at: copies, withIntermediateDirectories: true)
        for id in ids.prefix(6) {
            let photo = try XCTUnwrap(library.photo(id))
            XCTAssertGreaterThan(photo.state.changed, 0)
            for source in photo.sources {
                let whole = Locked(Data()), cutter = BackupCutter(source.kind, name: source.name, into: copies, piece: 100_000)
                try await source.read(false) {
                    whole.value.append($0)
                    try cutter.take($0)
                }
                let part = try cutter.finish()
                XCTAssertEqual(part.sha256, SHA256.hash(data: whole.value).map { String(format: "%02x", $0) }.joined())
                XCTAssertGreaterThan(part.size, 0)
                XCTAssertFalse((part.name as NSString).pathExtension.isEmpty, part.name)
            }
            // The iPhone is full
            do {
                try await photo.sources[0].read(false) { _ in throw CocoaError(.fileWriteOutOfSpace) }
                XCTFail("nobody heard of it")
            } catch { XCTAssertTrue(PhotoBackup.isNoRoom(error)) }
        }
        var some = 0
        XCTAssertEqual(library.each(["none of these"], true) { _ in some += 1 }, 1, "an album that isn't there")
        XCTAssertEqual(some, 0, "isn't all photos")
    }

    /// Worked out with Python's hashlib, as the NAS does it.
    func testTheHashIsTheNASs() throws {
        func blake(_ data: Data, by: Int = .max) -> String {
            var hash = Blake2b()
            for at in stride(from: 0, to: data.count, by: min(by, max(1, data.count))) { hash.update(data[at..<min(data.count, at + min(by, data.count))]) }
            return hash.finalize()
        }
        XCTAssertEqual(blake(Data()), "3345524abf6bbe1809449224b5972c41790b6cf2")
        XCTAssertEqual(blake(Data("abc".utf8)), "384264f676f39536840523f284921cdc68b6846b")
        XCTAssertEqual(blake(Data((0..<128).map { UInt8($0) })), "e6992372ab022447b34f6d6032fbab707a11adef", "a block exactly")
        XCTAssertEqual(blake(Data((0..<129).map { UInt8($0) })), "a7bf25f1599102ab631e3052e8303a2c097d1a7e")
        let thousand = Data((0..<1000).map { UInt8($0 % 251) })
        for by in [1, 7, 127, 128, 129, 256, 1000] { XCTAssertEqual(blake(thousand, by: by), "fc9a2426db78846a07219bc181a52bae9a62eacc", "\(by) at a time") }

        func file(_ data: Data) throws -> String { try FileHash.of(size: Int64(data.count)) { data[Int($0)..<min(data.count, Int($0) + $1)] } }
        XCTAssertEqual(try file(Data()), "5986a7c7ba2f2785346f974320032cb3bc6e1860")
        XCTAssertEqual(try file(thousand), "296af03c2e83644c55051e7db7274489964e4cbb")
    }

    /// The values the NAS's own tests go by, on both sides of the size where samples begin.
    func testBothHashesOfTheSameFilesAsOnTheNAS() throws {
        try FileManager.default.createDirectory(at: copies, withIntermediateDirectories: true)
        // Byte i is (i * 31 + i / 65536) % 251: the same 251 bytes over and over, begun elsewhere in every 64 KB
        let row = Data((0..<65536 + 251).map { UInt8($0 * 31 % 251) })
        for (size, hash, sha256) in [
            (0, "5986a7c7ba2f2785346f974320032cb3bc6e1860", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
            (3, "e181f70c54ee096f104e3d8ced5e1d060a8518c0", "94e1c77d23e949c5fe5b5309709054b595ae0ddd29b86b0b4f89ba8a7de870fe"),
            (1000, "b0e4382286be80ceaae96fade9816656cf594dfa", "f3f55c45264850b8475533289ff43ab81fa1eb3bf781267db645e1ce0c193379"),
            (67_108_864, "efefb5d7713aa8e39192e930241659dfc23d4be5", "4d26983e4820cae390072245a6c55461cb6b9da846c6580bf0e633eae5ff02ca"),
            (67_108_865, "41202521b98044b6d98f8e0e25f16a9381c248fe", "154e0694b0c9a2ef95b341cac8b8b78c457e8d75cd44007149b7dbb5c00ed272"),
            (70_000_000, "f3615dc230e8d520cd32fe34e3b712b1a31e1e16", "44014eaa1033ef60ead4baa17a33e44c6b9f80286d391ee521652635fe448080"),
        ] {
            let cutter = BackupCutter(.video, name: "a.mov", into: copies, piece: 8 << 20)
            for block in 0..<(size + 65535) / 65536 {
                let first = UInt8((block * 65536 * 31 + block) % 251)
                let from = try XCTUnwrap(row.firstIndex(of: first))
                try cutter.take(row[from..<from + min(65536, size - block * 65536)])
            }
            let part = try cutter.finish()
            XCTAssertEqual(part.size, Int64(size))
            XCTAssertEqual(part.hash, hash, "\(size)")
            XCTAssertEqual(part.sha256, sha256, "\(size)")
            for file in left { try FileManager.default.removeItem(at: copies.appendingPathComponent(file)) }
        }
    }

    /// Through the pieces it's cut into, at the size where the NAS begins to go by samples.
    func testABigFileIsCutAndKnown() throws {
        try FileManager.default.createDirectory(at: copies, withIntermediateDirectories: true)
        let some = Data((0..<251 * 4096).map { UInt8($0 % 251) }), piece: Int64 = 30 << 20
        func cut(_ size: Int, only: Set<Int>? = nil, known: BackupQuestion.Part? = nil) throws -> BackupQuestion.Part {
            let cutter = BackupCutter(.video, name: "a.mov", into: copies, piece: piece, only: only)
            var left = size
            while left > 0 {
                try cutter.take(some.prefix(left))
                left -= min(left, some.count)
            }
            return try cutter.finish(known: known)
        }
        var part = try cut(64 << 20)
        XCTAssertEqual(part.hash, "dbc392a890f0d1f666269b17b0bcac586cfc73bb")
        XCTAssertEqual(part.sha256, "98dc891b284e4d84ac25b0c0a24fdbe39a7f0dbd643ad5e8aa06e02fc6258254")
        part = try cut((64 << 20) + 1)
        XCTAssertEqual(part.hash, "0f6493aec2525d7931458f40ce6a8d8b625b3b2a", "by three samples")
        XCTAssertEqual(part.sha256, "113352d294fcac5a297615d7125b46d2c6bfd15e44bf39558f5bb2ad092a2b28")
        XCTAssertEqual(BackupParcel.copies(in: copies), ["video-0": piece, "video-1": piece, "video-2": (4 << 20) + 1])

        for file in left { try FileManager.default.removeItem(at: copies.appendingPathComponent(file)) }
        XCTAssertEqual(try cut((64 << 20) + 1, only: [2], known: part), part)
        XCTAssertEqual(left, ["video-2"], "only what's missing")
        XCTAssertNotEqual(try cut(64 << 20, only: [2], known: part), part, "it's another file by now")
    }

    // What was chosen

    /// Without this everybody's choice would be gone with the first version that has more to choose.
    func testWhatAnEarlierVersionWroteDownIsStillRead() throws {
        defaults.set(Data(#"{"NAS-A owner": {"isOn": true, "folder": "Photos/Phone", "videos": false, "mobileData": true}}"#.utf8), forKey: "backup.choices")
        let choice = PhotoBackup.Choices(defaults: defaults)["NAS-A owner"]
        XCTAssertEqual(choice, .init(isOn: true, folder: "Photos/Phone", videos: false, mobileData: true))
        XCTAssertNil(choice.albums, "all photos")
        XCTAssertEqual(choice.pattern, "{year}/{year}-{month}")
        var new = choice
        (new.albums, new.pattern, new.leftOut) = (["a"], "{device}", [.init(id: "A", name: "a.heic", why: "", when: .init(timeIntervalSince1970: 5))])
        PhotoBackup.Choices(defaults: defaults)["NAS-A owner"] = new
        XCTAssertEqual(PhotoBackup.Choices(defaults: defaults)["NAS-A owner"], new)
    }

    func testWhereAPatternLeads() {
        let day = DateComponents(calendar: .init(identifier: .gregorian), year: 2026, month: 3, day: 9).date!
        func place(_ pattern: String) -> String { PhotoBackup.place(of: day, in: "Photos/Phone", by: pattern) }
        XCTAssertEqual(place(PhotoBackup.usualPattern), PhotoBackup.month(of: day, in: "Photos/Phone"))
        XCTAssertEqual(place("{year}/{month} from {device}/{day}"), "Photos/Phone/2026/03 from \(ThisDevice.name)/09")
        XCTAssertEqual(place(""), "Photos/Phone")
        for good in [PhotoBackup.usualPattern, "", "Camera", "{day}", "a/b/c/d/e/f"] { XCTAssertNil(PhotoBackup.trouble(withPattern: good), good) }
        for bad in ["..", "a/../b", ".hidden", "{week}", "{year", "a//b", "a:b", "a/b/c/d/e/f/g", String(repeating: "x", count: 201), "a."] { XCTAssertNotNil(PhotoBackup.trouble(withPattern: bad), bad) }
    }

    func testWhenAPhotoWasTaken() throws {
        let zone = try XCTUnwrap(TimeZone(secondsFromGMT: 3600))
        XCTAssertEqual(PhotoBackup.moment(Date(timeIntervalSince1970: 1_798_131_791), in: zone), "2026-12-24T18:03:11+01:00")
        XCTAssertNil(PhotoBackup.moment(.distantPast))
        XCTAssertNil(PhotoBackup.moment(Date(timeIntervalSince1970: 1e12)))
    }

    func testAPieceSaysWhatItWasForToAnAppStartedAgain() throws {
        let ticket = PhotoBackup.Ticket(asset: "A1/L0/001", file: "photo-3", folder: "Photos", name: "a.heic", size: 12, list: "backup-1.txt",
                                        piece: .init(place: "copy", turn: "t", state: .init(changed: 4, isEdited: true), whole: 90))
        XCTAssertEqual(PhotoBackup.Ticket(ticket.text), ticket)
        XCTAssertEqual(ticket.place, "copy")
        let url = try XCTUnwrap(URL(string: "http://nas.local/api/photos/backup/x/photo/0"))
        func answer(_ status: Int, _ body: String) -> BackupWire.Outcome {
            BackupWire.outcome(HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil), Data(body.utf8), nil, isPiece: true)
        }
        XCTAssertEqual(answer(200, #"{"left": 3, "done": false}"#), .took(left: 3, done: false, path: nil))
        XCTAssertEqual(answer(200, #"{"left": 0, "done": true, "items": [4], "path": "a"}"#), .took(left: 0, done: true, path: "a"))
        XCTAssertEqual(answer(200, "<html>Welcome to our Wi-Fi</html>"), .refused(.notNasby), "not the NAS's words, so not sent")
        XCTAssertEqual(answer(200, #"{"path": "Photos/a.heic", "bytes": 3}"#), .refused(.notNasby))
    }
}
