import ImageIO
import SwiftUI
import Testing
import UniformTypeIdentifiers
@testable import Nasby

/// Answers by path. These tests run side by side, so one answer is written at a time.
private final class Stub: URLProtocol {
    static let answers = Locked<[String: (status: Int, body: Data)]>([:])
    private static let turn = NSLock()

    static func client(_ host: String) -> NasbyClient {
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Stub.self]
        return NasbyClient(base: URL(string: "http://\(host).test")!, token: "abc", session: URLSession(configuration: setup))
    }

    static func say(_ host: String, _ path: String, _ status: Int = 200, _ body: String) { say(host, path, status, Data(body.utf8)) }
    static func say(_ host: String, _ path: String, _ status: Int = 200, _ body: Data) {
        turn.withLock { answers.value["\(host).test\(path)"] = (status, body) }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard let url = request.url else { return }
        let answer = Self.answers.value["\(url.host ?? "")\(url.path)"] ?? (404, Data(#"{"detail": "Not Found"}"#.utf8))
        client?.urlProtocol(self, didReceive: HTTPURLResponse(url: url, statusCode: answer.status, httpVersion: nil, headerFields: nil)!, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: answer.body)
        client?.urlProtocolDidFinishLoading(self)
    }
}

private func shot(_ n: Int, taken: String? = nil, ratio: Double? = nil) -> Shot {
    let url = URL(string: "http://nas.test/api/thumb/\(n)")!
    var out = Shot(id: "n\(n)", home: .nas(n), name: "IMG_\(n).jpg", taken: Shot.wallClock(taken), isVideo: false, length: nil, thumb: url, big: url, play: nil)
    out.ratio = ratio
    return out
}

/// A plain picture's file, made the same way on an iPhone and on a Mac.
private func drawn(_ width: Int, _ height: Int, as type: UTType) -> Data {
    let paper = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                          bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
    let out = NSMutableData(), file = CGImageDestinationCreateWithData(out, type.identifier as CFString, 1, nil)!
    CGImageDestinationAddImage(file, paper.makeImage()!, nil)
    CGImageDestinationFinalize(file)
    return out as Data
}

private func folder() -> URL { FileManager.default.temporaryDirectory.appendingPathComponent("thumbs-\(UUID().uuidString)", isDirectory: true) }

private func files(in root: URL) -> [URL] {
    (FileManager.default.enumerator(at: root, includingPropertiesForKeys: [.isRegularFileKey])?.allObjects as? [URL] ?? [])
        .filter { (try? $0.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true }
}

struct PhotoMonthsTests {
    @Test func monthsAreRead() async throws {
        let client = Stub.client("months")
        Stub.say("months", "/api/photos/nas/months", 200, #"{"months": [{"month": "2026-12", "n": 214}, {"month": "undated", "n": 3}]}"#)
        let got = try await client.photoMonths(nas: true, kind: "image", screenshots: false, exclude: [])
        #expect(got?.months == [PhotoMonth(month: "2026-12", n: 214), PhotoMonth(month: "undated", n: 3)])
    }

    @Test func aMonthBringsShapesLengthsAndWhereToReadOn() async throws {
        let client = Stub.client("month")
        Stub.say("month", "/api/photos/nas", 200, #"{"items": [{"id": 1, "name": "a.mov", "kind": "video", "path": "a.mov", "ratio": 1.5, "length": "0:34"}], "next": null, "after": "x7"}"#)
        let got = try await client.nasPhotos(month: "2026-12", after: nil, kind: "video", screenshots: false, exclude: [])
        #expect(got.items.first?.ratio == 1.5)
        #expect(got.items.first?.length == "0:34")
        #expect(got.after == "x7")
    }

    /// A NAS from before the months: its timeline is read by page, and nothing is said to be wrong.
    @Test(arguments: [404, 403, 405, 422])
    func anOlderNASHasNoMonths(status: Int) async throws {
        let host = "old\(status)", client = Stub.client(host)
        Stub.say(host, "/api/photos/nas/months", status, #"{"detail": "Not Found"}"#)
        #expect(try await client.photoMonths(nas: true, kind: "image", screenshots: false, exclude: []) == nil)
    }

    @Test func troubleIsNotAnOlderNAS() async {
        let client = Stub.client("broken")
        Stub.say("broken", "/api/photos/nas/months", 500, #"{"detail": "No database"}"#)
        await #expect(throws: (any Error).self) { try await client.photoMonths(nas: true, kind: "image", screenshots: false, exclude: []) }
    }
}

/// The NAS writes `taken` two ways: the camera's clock with no zone, and, without a camera date, the file's moment with one.
/// The device's zone is one for the whole app: nothing here waits between changing it and putting it back.
@Suite(.serialized)
struct NasPhotoDateTests {
    @Test func theCamerasClockStandsAndAFilesMomentFollowsTheDevice() throws {
        let before = ProcessInfo.processInfo.environment["TZ"]
        func device(_ zone: String?) {
            if let zone { setenv("TZ", zone, 1) } else { unsetenv("TZ") }
            tzset()
            NSTimeZone.resetSystemTimeZone()
        }
        device("America/Los_Angeles")
        defer { device(before) }
        #expect(TimeZone.current.secondsFromGMT(for: Date(timeIntervalSince1970: 1_798_000_000)) == -8 * 3600)
        let body = #"{"items": [{"id": 1, "name": "a.jpg", "kind": "image", "path": "a.jpg", "taken": "2026-12-03T05:20:24"}, {"id": 2, "name": "b.jpg", "kind": "image", "path": "b.jpg", "taken": "2026-12-30T23:48:08Z"}], "next": null}"#
        let taken = try NasbyClient.decoder.decode(NasPhotos.self, from: Data(body.utf8)).items.map(\.taken)
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .current
        let shown = try taken.map { calendar.dateComponents([.day, .hour, .minute], from: try #require($0)) }
        #expect(shown.map(\.day) == [3, 30])
        #expect(shown.map(\.hour) == [5, 15])
        #expect(shown.map(\.minute) == [20, 48])
    }
}

struct TimelineLayoutTests {
    private func style(_ width: CGFloat, rows: CGFloat? = nil, years: CGFloat = 0) -> TimelineLayout.Style {
        TimelineLayout.Style(width: width, gap: 2, columns: 4, rowHeight: rows, heading: 40, yearHeading: years)
    }

    @Test func squaresStandFourAcrossAndTheWholeLibraryIsLaidOutFromTheCounts() {
        let months = [MonthSection(id: "2026-12", month: "2026-12", listed: 9), MonthSection(id: "2026-11", month: "2026-11", listed: 200_000)]
        let layout = TimelineLayout(months, style: style(406))
        let tile: CGFloat = (406 - 6) / 4
        #expect(layout.y(of: 1) == 40 + 3 * (tile + 2))
        #expect(layout.height == layout.y(of: 1) + 40 + 50_000 * (tile + 2))
        // Only the rows that are asked for are made
        let rows = layout.rows(in: 2_000_000...2_000_800)
        #expect(rows.count < 12)
        #expect(rows.allSatisfy { $0.month == 1 && $0.widths.count == 4 })
    }

    @Test func wideRowsKeepEachPhotosShape() throws {
        var month = MonthSection(id: "2026-12", month: "2026-12", listed: 5, whole: true)
        month.shots = [2.0, 1.0, 0.5, 1.5, 1.0].enumerated().map { shot($0.offset, ratio: $0.element) }
        month.shapes = month.shots.map(MonthSection.shape)
        let layout = TimelineLayout([month], style: style(1000, rows: 200))
        let first = try #require(layout.rows(in: 0...layout.height).first { !$0.isHeading })
        #expect(first.widths.count == 4)
        #expect(abs(first.widths.reduce(0, +) + 6 - 1000) < 0.5)
        #expect(abs(first.widths[0] - first.tile * 2) < 0.5)
        // The last of a month isn't stretched across
        #expect(layout.rows(in: 0...layout.height).last?.widths == [200])
    }

    @Test func aPhotoStaysWhereItIsWhenAMonthAboveIsFilledIn() throws {
        var months = [MonthSection(id: "2026-12", month: "2026-12", listed: 30), MonthSection(id: "2026-11", month: "2026-11", listed: 30)]
        let before = TimelineLayout(months, style: style(1000, rows: 200))
        let at = before.y(of: 1) + 90
        let anchor = try #require(before.anchor(at: at))
        months[0].shapes = Array(repeating: 3, count: 30)
        let after = TimelineLayout(months, style: style(1000, rows: 200))
        let now = try #require(after.y(of: anchor))
        #expect(abs((now - after.y(of: 1)) - (at - before.y(of: 1))) < 0.5)
    }

    @Test func onlyWhatIsNearIsWanted() {
        let months = [MonthSection(id: "2026-12", month: "2026-12", listed: 400), MonthSection(id: "2026-11", month: "2026-11", listed: 400)]
        let layout = TimelineLayout(months, style: style(406))
        let wanted = layout.wanted(in: 0...800)
        #expect(wanted["2026-11"] == nil)
        #expect((wanted["2026-12"] ?? 0) < 40)
    }

    @Test func aYearStandsAboveItsFirstMonth() {
        let months = ["2026-12", "2026-11", "2025-12", "undated"].map { MonthSection(id: $0, month: $0, listed: 1) }
        let layout = TimelineLayout(months, style: style(406, years: 30))
        #expect(layout.rows(in: 0...layout.height).filter(\.isHeading).map(\.year) == [true, false, true, false])
    }

    @Test func theFirstOfEachDayCarriesItsDateAndTheUndatedNone() {
        let shots = [shot(1, taken: "2026-12-03T10:00:00"), shot(2, taken: "2026-12-03T09:00:00"), shot(3, taken: "2026-12-01T09:00:00"), shot(4)]
        #expect(MonthSection.firstsOfDays(shots) == [0, 2])
    }
}

@MainActor
struct TimelineTests {
    private let months = [PhotoMonth(month: "2026-12", n: 3), PhotoMonth(month: "2026-11", n: 2)]

    @Test func aMonthIsReadOnUntilItIsWhole() async throws {
        let timeline = Timeline()
        timeline.set(months)
        try await timeline.readOn("2026-12", mode: .show) { _, after in
            #expect(after == nil)
            return ([shot(1), shot(2)], "more")
        }
        #expect(timeline.next(["2026-12": 3]) == "2026-12")
        try await timeline.readOn("2026-12", mode: .show) { _, after in
            #expect(after == "more")
            return ([shot(3)], nil)
        }
        #expect(timeline.sections[0].whole && timeline.shots.count == 3)
        #expect(timeline.next(["2026-12": 3]) == nil)
    }

    @Test func whatIsTrashedLeavesTheGridAndTheCount() async throws {
        let timeline = Timeline()
        timeline.set(months)
        try await timeline.readOn("2026-12", mode: .show) { _, _ in ([shot(1), shot(2), shot(3)], nil) }
        timeline.drop(["n2"])
        #expect(timeline.sections[0].count == 2)
        #expect(timeline.shots.map(\.id) == ["n1", "n3"])
    }

    @Test func farMonthsAreLetGoAndKeepTheirPlace() async throws {
        let timeline = Timeline()
        timeline.set([PhotoMonth(month: "2026-12", n: 2), PhotoMonth(month: "2026-11", n: 2), PhotoMonth(month: "2026-10", n: 2)])
        for (i, id) in ["2026-12", "2026-11", "2026-10"].enumerated() {
            try await timeline.readOn(id, mode: .show) { _, _ in ([shot(i * 2), shot(i * 2 + 1)], nil) }
        }
        timeline.trim(keeping: ["2026-10"], room: 4)
        #expect(timeline.sections.map(\.shots.count) == [0, 2, 2])
        #expect(timeline.sections.map(\.count) == [2, 2, 2])
    }

    @Test func pagesOfAnOlderNASAreLaidOutByMonth() {
        let timeline = Timeline()
        timeline.set(shots: [shot(1, taken: "2026-12-03T10:00:00"), shot(2, taken: "2026-11-01T09:00:00"), shot(3)])
        #expect(timeline.sections.map(\.month) == ["2026-12", "2026-11", "undated"])
        #expect(timeline.sections.map(\.whole) == [true, true, true])
    }

    /// A link is to the photo as it's shown: to the original, it gave away what had been cropped off.
    @Test func aLinkToAnEditedPhotoIsToTheEdit() {
        var edited = shot(1), plain = shot(2)
        edited.file = Item(id: 1, path: "Photos/a.heic", name: "a.heic", ext: ".heic")
        edited.edit = 9
        plain.file = Item(id: 2, path: "Photos/b.heic", name: "b.heic", ext: ".heic")
        #expect(ShotDeeds.Ask(what: .link, shots: [edited]).linked == .file(id: 9, name: "a.heic"))
        #expect(ShotDeeds.Ask(what: .link, shots: [plain]).linked == .file(id: 2, name: "b.heic"))
        #expect(ShotDeeds.Ask(what: .link, shots: [shot(3)]).linked == nil)
    }
}

struct KeptThumbsTests {
    private let url = URL(string: "http://nas.test/api/thumb/1?v=10")!

    @Test func keptForTheNextStartAndOnlyForItsAccount() throws {
        let root = folder()
        defer { try? FileManager.default.removeItem(at: root) }
        let first = KeptThumbs(root: root)
        first.write(Data([1]), for: url, round: first.round)
        #expect(files(in: root).isEmpty)        // nobody signed in
        first.belong(to: "ann")
        first.write(Data([1, 2]), for: url, round: first.round)
        let next = KeptThumbs(root: root)
        next.belong(to: "ann")
        #expect(next.read(url) == Data([1, 2]))
        #expect(next.read(URL(string: "https://elsewhere/api/thumb/1?v=10")!) == Data([1, 2]))
        #expect(next.read(URL(string: "http://nas.test/api/thumb/1?v=11")!) == nil)     // the picture has changed
        // A Mac leaves the whole caches folder out of its backups, and GitHub's doesn't tell of this mark
        #if os(iOS)
        #expect(try root.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup == true)
        #endif
        next.belong(to: "ben")
        #expect(next.read(url) == nil)
        #expect(files(in: root).isEmpty)
    }

    @Test func theOldestGoWhenThereIsNoRoom() async throws {
        let root = folder()
        defer { try? FileManager.default.removeItem(at: root) }
        let shelf = KeptThumbs(root: root, limit: 100)
        shelf.belong(to: "ann")
        let urls = (1...4).map { URL(string: "http://nas.test/api/thumb/\($0)")! }
        for url in urls {
            shelf.write(Data(count: 30), for: url, round: shelf.round)
            try await Task.sleep(for: .milliseconds(20))
        }
        #expect(shelf.read(urls[0]) == nil)
        #expect(shelf.read(urls[3]) != nil)
        #expect(files(in: root).count * 30 <= 100)
    }

    @Test func afterAWeekItGoesThoughNobodyLooksAtIt() {
        let root = folder()
        defer { try? FileManager.default.removeItem(at: root) }
        let shelf = KeptThumbs(root: root)
        shelf.belong(to: "ann")
        shelf.write(Data([1]), for: url, round: shelf.round)
        shelf.sweep(now: .now + KeptThumbs.shelfLife - 60)
        #expect(files(in: root).count == 1)
        shelf.sweep(now: .now + KeptThumbs.shelfLife + 60)
        #expect(files(in: root).isEmpty)
    }

    @MainActor @Test func whatIsGoneFromTheTimelineLeavesNoPicture() {
        let root = folder()
        defer { try? FileManager.default.removeItem(at: root) }
        let shelf = KeptThumbs(root: root), client = Stub.client("gone")
        shelf.belong(to: "ann")
        let shots = [1, 2].map { client.shot(NasPhoto(id: $0, name: "a.jpg", kind: "image", path: "Pics/a.jpg", size: 10)) }
        for shot in shots { shelf.write(Data([1]), for: shot.thumb, round: shelf.round) }
        PhotosView.forget(shots, but: [shots[1]], in: shelf)
        #expect(shelf.read(shots[0].thumb) == nil)
        #expect(shelf.read(shots[1].thumb) != nil)
    }

    @Test func whatWasAskedBeforeItWasEmptiedIsNotWritten() {
        let root = folder()
        let shelf = KeptThumbs(root: root)
        shelf.belong(to: "ann")
        let round = shelf.round
        shelf.removeAll()
        shelf.write(Data([1]), for: url, round: round)
        #expect(files(in: root).isEmpty)
    }
}

/// Through the app's own shelf, which is one for all: one test at a time.
@MainActor @Suite(.serialized)
struct KeptPicturesTests {
    private static let picture = drawn(4, 4, as: .png)

    private func shelf() -> (KeptThumbs, URL) {
        let root = folder(), shelf = KeptThumbs(root: root)
        shelf.belong(to: "ann")
        Pictures.shared.kept = shelf
        return (shelf, root)
    }

    private func written(_ root: URL) async throws -> Int {
        for _ in 0..<100 where files(in: root).isEmpty { try await Task.sleep(for: .milliseconds(20)) }
        return files(in: root).count
    }

    @Test func noneIsKeptOfASensitiveOneAndOneMarkedLaterIsTakenAway() async throws {
        let (shelf, root) = shelf()
        defer { Pictures.shared.kept = KeptThumbs() }
        let client = Stub.client("pictures")
        Stub.say("pictures", "/api/thumb/1", 200, Self.picture)
        Stub.say("pictures", "/api/thumb/2", 200, Self.picture)
        #expect(await Pictures.shared.image(client.url("/api/thumb/2"), from: client, keep: false) != nil)
        #expect(await Pictures.shared.image(client.url("/api/thumb/1"), from: client, keep: true) != nil)
        #expect(try await written(root) == 1)
        #expect(shelf.read(client.url("/api/thumb/2")) == nil)
        _ = await Pictures.shared.image(client.url("/api/thumb/1"), from: client, keep: false)
        #expect(files(in: root).isEmpty)
    }

    @Test func signingOutLeavesNone() async {
        let (shelf, root) = shelf()
        defer { Pictures.shared.kept = KeptThumbs() }
        shelf.write(Data([1]), for: URL(string: "http://nas.test/api/thumb/1")!, round: shelf.round)
        #expect(files(in: root).count == 1)
        let name = "thumbs-\(UUID().uuidString)"
        let session = Session(signedInTo: Stub.client("signout"), defaults: UserDefaults(suiteName: name)!)
        await session.signOut()
        #expect(files(in: root).isEmpty)
        UserDefaults(suiteName: name)?.removePersistentDomain(forName: name)
    }
}

struct FullPictureTests {
    @Test func askedForOnlyPastThePreviewsOwnPixels() {
        let box = CGSize(width: 400, height: 800), preview = CGSize(width: 1600, height: 1200)
        #expect(!FullPicture.isNeeded(scale: 1, preview: preview, box: box, pixelsPerPoint: 3))
        #expect(FullPicture.isNeeded(scale: 2, preview: preview, box: box, pixelsPerPoint: 3))
        #expect(!FullPicture.isNeeded(scale: 1.2, preview: preview, box: box, pixelsPerPoint: 3))
    }

    @Test func aHugeOneIsDecodedNoBiggerThanAsked() throws {
        let file = folder().appendingPathExtension("jpg")
        defer { try? FileManager.default.removeItem(at: file) }
        try drawn(900, 600, as: .jpeg).write(to: file)
        #expect(FullPicture.decode(file, longest: 300)?.pixels == CGSize(width: 300, height: 200))
        #expect(FullPicture.decode(file.appendingPathExtension("nothing")) == nil)
    }
}
