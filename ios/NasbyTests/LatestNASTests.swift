import XCTest
@testable import Nasby

/// What came with Nasby 0.24 to 0.26 and with the repairs after it: what's asked of the NAS for each, and what the app
/// does on an older one. No server needed: the replies are made here.
@MainActor
final class LatestNASTests: XCTestCase {
    private struct Sent: Sendable {
        var what: String
        var address: String
        var body: Data
    }

    private final class Desk: @unchecked Sendable {
        private let lock = NSLock()
        private var says: [String: String] = [:]
        private var sent: [Sent] = []

        func begin(_ says: [String: String]) { lock.withLock { (self.says, sent) = (says, []) } }
        func take(_ asked: Sent) -> String? { lock.withLock { sent.append(asked); return says[asked.what] } }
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
            let said = Self.desk.take(Sent(what: "\(request.httpMethod ?? "GET") \(url.path)", address: url.absoluteString, body: body))
            guard let http = HTTPURLResponse(url: url, statusCode: said == nil ? 404 : 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data((said ?? #"{"detail": "Not Found"}"#).utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ says: [String: String]) -> NasbyClient {
        Told.desk.begin(says)
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://latest.test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private var asked: [String] { Told.desk.all.map(\.what) }

    private func sent(_ what: String) throws -> J {
        try JSONDecoder().decode(J.self, from: XCTUnwrap(Told.desk.all.last { $0.what == what }?.body, "\(what) wasn't asked for"))
    }

    private func decoded<T: Decodable>(_ json: String) throws -> T { try NasbyClient.decoder.decode(T.self, from: Data(json.utf8)) }

    private func config(_ version: String, owner: Bool = true, _ more: String = "") throws -> ServerConfig {
        try decoded(#"{"version": "\#(version)", "me": {"name": "Sam", "role": "\#(owner ? "owner" : "editor")", "owner": \#(owner)}, "immich": false, "inbox": "", "categories": [], "thumb_exts": []\#(more)}"#)
    }

    // ---------------------------------------------------------------- the NAS's recycle folders (0.26.0)

    func testTheRecycleFoldersAreTheOwnersOnANASThatLooksIntoThem() throws {
        XCTAssertTrue(Recycle.isThere(on: try config("0.26.0")))
        XCTAssertFalse(Recycle.isThere(on: try config("0.25.1")))
        XCTAssertFalse(Recycle.isThere(on: try config("0.26.0", owner: false)))
        XCTAssertFalse(Recycle.isThere(on: nil))
    }

    func testARecycleFolderAsItWasMeasured() async throws {
        let client = nas(["GET /api/analytics/recycle": #"""
        {"running": false, "bin": {"at": "2026-12-25T08:00:00+00:00", "root": "/volume1", "truncated": true, "bytes": 5200000, "files": 1204, "count": 101, "folders": [
          {"path": "/volume1/homes/ann/#recycle", "bytes": 5200000, "files": 1204, "opens": true,
           "largest": [{"path": "Old/film.mkv", "bytes": 4000000, "changed": 1700000000.5}, {"path": "top.iso", "bytes": 900000, "changed": 0}],
           "oldest": [{"path": "caf\uFFFD.txt", "bytes": 3, "changed": null}]}]}}
        """#])
        let bin = try await XCTUnwrapAsync(client.recycleBin().bin)
        XCTAssertEqual(RecycleBinView.total(bin), "\(Words.size(5_200_000)!) in 1,204 files")
        let folder = bin.folders[0]
        XCTAssertEqual(folder.largest.map(\.name), ["film.mkv", "top.iso"])
        XCTAssertEqual(folder.largest.map(\.folder), ["Old", ""])
        XCTAssertNotNil(folder.largest[0].changedOn)
        XCTAssertNil(folder.largest[1].changedOn, "0 is no date")
        XCTAssertTrue(folder.oldest[0].isUnreadable, "its name isn't text on the disk: the NAS can't be asked for it")
        XCTAssertFalse(folder.largest[0].isUnreadable)
        let now = try XCTUnwrap(Dates.parse("2026-12-25T10:00:00+00:00"))
        let words = RecycleBinView.measured(bin, now: now)
        XCTAssertTrue(words.contains("in /volume1. Other volumes and drives aren't included."), words)
        XCTAssertTrue(words.hasSuffix("so some files may be missing."), words)
    }

    func testAFolderAndAFileInARecycleFolderAreAskedForByTheirWholePlace() async throws {
        let client = nas(["GET /api/recycle/list": #"""
        {"folder": "/volume1/#recycle", "path": "A & B", "folders": [{"name": "x", "path": "A & B/x", "bytes": 0, "changed": 0, "opens": true}],
         "files": [{"name": "a+b.txt", "path": "A & B/a+b.txt", "bytes": 12, "changed": 1700000000, "opens": true}, {"name": "?", "path": "A & B/?", "bytes": 1, "changed": 0, "opens": false}], "more": 3}
        """#])
        let inside = try await client.recycled(in: "/volume1/#recycle", at: "A & B")
        XCTAssertEqual(inside.folders.map(\.path), ["A & B/x"])
        XCTAssertEqual(inside.files.map(\.isUnreadable), [false, true])
        XCTAssertEqual(inside.more, 3)
        func query(_ url: URL?) -> [String: String] {
            let items = url.flatMap { URLComponents(url: $0, resolvingAgainstBaseURL: false)?.queryItems } ?? []
            return Dictionary(items.map { ($0.name, $0.value ?? "") }) { $1 }
        }
        let listed = URL(string: try XCTUnwrap(Told.desk.all.last?.address))
        XCTAssertEqual(query(listed), ["folder": "/volume1/#recycle", "path": "A & B"])
        let file = client.recycledFileURL("A & B/a+b.txt", in: "/volume1/#recycle")
        XCTAssertEqual(query(file), ["folder": "/volume1/#recycle", "path": "A & B/a+b.txt", "download": "true"])
        XCTAssertTrue(file.absoluteString.contains("a%2Bb.txt"), "a plus sign as it is would reach the NAS as a space: \(file.absoluteString)")
    }

    /// Analytics leads there from the idea too, where there's a page to go to.
    func testWhatsUsingTheSpaceSaysWhatTheDiskSaysIsFree() {
        let groups = [Insight.Analytics.GroupSum(name: "Your files", bytes: .init(90)), .init(name: "Backups", bytes: .init(0))]
        // Only Nasby's folder is measured: the rest of what's in use isn't free
        XCTAssertEqual(Insight.parts(groups, used: 950, total: 1000, free: 50),
                       [.init(name: "Your files", bytes: 90), .init(name: "Not measured", bytes: 860, look: .unmeasured), .init(name: "Free", bytes: 50, look: .free)])
        // The little a disk keeps for itself is no news, and a full one has nothing free to show
        XCTAssertEqual(Insight.parts(groups, used: 99, total: 1000, free: 901).map(\.name), ["Your files", "Free"])
        XCTAssertEqual(Insight.parts(groups, used: 90, total: 90, free: 0).map(\.name), ["Your files"])
    }

    /// Many disks hold 5% of their room back for the system. That's neither free nor used, so it isn't something that wasn't measured.
    func testTheRoomADiskHoldsBackIsntCalledNotMeasured() {
        let groups = [Insight.Analytics.GroupSum(name: "Your files", bytes: .init(500))]
        XCTAssertEqual(Insight.parts(groups, used: 500, total: 1000, free: 450),
                       [.init(name: "Your files", bytes: 500), .init(name: "Free", bytes: 450, look: .free)])
        // What's in use and wasn't measured is still said, without that room
        XCTAssertEqual(Insight.parts(groups, used: 620, total: 1000, free: 330).first { $0.look == .unmeasured }?.bytes, 120)
    }

    func testAnalyticsLeadsToTheRecycleFolders() throws {
        let a: Insight.Analytics = try decoded(#"{"index": {"cleanup": {}}, "volume": {"recycle": 5000000000}}"#)
        guard let old = AnalyticsView.ideas(a).first(where: { $0.title.localizedCaseInsensitiveContains("recycle") }) else { return XCTFail("no idea about the recycle bin") }
        XCTAssertNil(old.page)
        let new = try XCTUnwrap(AnalyticsView.ideas(a, bins: true).first { $0.title == old.title })
        XCTAssertEqual(new.page?.title, "See what's in it")
        XCTAssertEqual(new.page?.to, Page.recycle.route)
    }

    // ---------------------------------------------------------------- packages (0.24.0)

    func testThePackageAFileIsAbout() throws {
        let extras: ItemExtras = try decoded(#"""
        {"id": 5, "shipping": {"carrier": "ups", "carrier_name": "UPS", "number": "1Z999AA10123456784", "url": "https://www.ups.com/track?tracknum=1Z999AA10123456784", "direct": true,
          "direction": "received", "service": "Ground", "weight": "2 lb",
          "from": {"name": "Ann Lee", "company": "", "street": "12 Main St", "city": "Reno", "state": "NV", "zip": "89501", "country": ""}, "to": {"name": "Sam"}}}
        """#)
        let package = try XCTUnwrap(extras.shipping)
        XCTAssertEqual(ShippingCard.title(package), "UPS Ground")
        XCTAssertEqual(package.from?.line, "Ann Lee, 12 Main St, Reno NV 89501")
        XCTAssertEqual(package.to?.line, "Sam")
        XCTAssertEqual(package.page?.host(), "www.ups.com")
        XCTAssertEqual(ShippingCard.leads(package), "Opens UPS's own page with this number.")
    }

    /// What's read off a paper says where the link leads: nothing but a web page is opened.
    func testOnlyAWebPageIsOpenedForAPackage() throws {
        func page(_ url: String) throws -> URL? {
            let package: ItemExtras.Shipping = try decoded(#"{"carrier_name": "UPS", "number": "1", "url": \#(url)}"#)
            return package.page
        }
        XCTAssertNil(try page(#""javascript:alert(1)""#))
        XCTAssertNil(try page(#""tel:911""#))
        XCTAssertNil(try page("null"))
        XCTAssertNotNil(try page(#""https://t.17track.net/en#nums=1""#))
        let none: ItemExtras = try decoded(#"{"id": 5, "shipping": null}"#)
        XCTAssertNil(none.shipping)
        let older: ItemExtras = try decoded(#"{"id": 5}"#)
        XCTAssertNil(older.shipping)
    }

    // ---------------------------------------------------------------- document types under headings (0.24.1)

    func testDocumentTypesUnderTheNASsHeadings() throws {
        let nas = try config("0.24.1", #", "doc_types": ["bill", "letter", "my own", "other", "passport"], "doc_type_groups": [{"label": "Money", "types": ["bill"]}, {"label": "People", "types": ["passport", "letter"]}, {"label": "Else", "types": ["other"]}]"#)
        let all = DocTypes.all(on: nas)
        XCTAssertEqual(all.map(\.label), ["Money", "People", "Else", ""])
        XCTAssertEqual(all.map(\.types), [["bill"], ["passport", "letter"], ["other"], ["my own"]])
        // One the NAS doesn't have any more is still there to be seen, and to be kept
        XCTAssertEqual(DocTypes.all(on: nas, with: "vital record").last?.types, ["my own", "vital record"])
        XCTAssertEqual(DocTypes.title("other"), "Uncategorized")
        XCTAssertEqual(DocTypes.title("vital record"), "Vital Record")

        // An older one has a plain list
        let old = try config("0.23.23", #", "doc_types": ["bill", "other"]"#)
        XCTAssertEqual(DocTypes.all(on: old), [DocTypes.Group(label: "", types: ["bill", "other"])])

        // In the search filters what's under no heading is said to be so, but only beside others that are
        XCTAssertEqual(SearchFiltersSheet.headed(["letter", "my own", "bill"], .docType, by: nas.docTypeGroups).map(\.label), ["Money", "People", "Not sorted"])
        XCTAssertEqual(SearchFiltersSheet.headed(["bill", "other"], .docType, by: nil).map(\.label), [""])
        XCTAssertEqual(SearchFiltersSheet.headed(["2025", "2024"], .category, by: nas.docTypeGroups).map(\.types), [["2025", "2024"]])
    }

    func testFilesWithoutADocumentTypeAreSortedAgain() async throws {
        let stats = #""totals": {"n": 10, "bytes": 2048}, "kinds": [], "pending": 0, "errors": [], "status": [{"status": "done", "n": 10}], "state": {}, "immich": false"#
        let counts: Insight.Counts = try decoded("{\(stats), \"uncategorized\": 12}")
        XCTAssertEqual(counts.uncategorized, 12)
        let older: Insight.Counts = try decoded("{\(stats)}")
        XCTAssertEqual(older.uncategorized, 0)
        XCTAssertEqual(StatusDetailsCard.untyped(1), "1 file has no document type.")
        XCTAssertEqual(StatusDetailsCard.untyped(1204), "1,204 files have no document type.")
        let client = nas(["POST /api/reprocess": #"{"ok": true, "queued": 12}"#])
        _ = try await client.queue(.types)
        XCTAssertEqual(try sent("POST /api/reprocess"), ["scope": "uncategorized"])
    }

    // ---------------------------------------------------------------- files that belong to apps (0.24.0)

    func testWhatTheLastScanLeftOutAsProgramsOwn() throws {
        func layout(_ more: String) throws -> Volumes.Layout { try decoded(#"{"available": true, "main": "/nas"\#(more)}"#) }
        let apps = try XCTUnwrap(layout(#", "app_files": {"folders": [{"path": "Backups/Mac/Library", "why": "A Mac's Library folder"}], "count": 1200, "files": 1}"#).appFiles)
        XCTAssertEqual(apps.folders.map(\.path), ["Backups/Mac/Library"])
        XCTAssertEqual(IndexedVolumesView.leftOutOf(apps), "The last scan left out 1,200 folders and 1 single file.")
        XCTAssertEqual(IndexedVolumesView.leftOutOf(.init(folders: [], count: 1, files: 0)), "The last scan left out 1 folder.")
        XCTAssertEqual(IndexedVolumesView.leftOutOf(.init(folders: [], count: 0, files: 2)), "The last scan left out 2 single files.")
        XCTAssertNil(try layout(#", "app_files": null"#).appFiles)
        XCTAssertNil(try layout("").appFiles, "an older one has no such thing")
    }

    func testAProgramsFolderIsIndexedBesideTheOnesTheNASHasNow() async throws {
        let client = nas(["GET /api/settings": #"{"values": {"app_files_keep": ["Old ", "Backups/PC"]}}"#, "PUT /api/settings": #"{"values": {}}"#])
        var went = try await client.indexAnyway(folder: "Backups/Mac/Library")
        XCTAssertTrue(went)
        XCTAssertEqual(try sent("PUT /api/settings"), ["app_files_keep": ["Old ", "Backups/PC", "Backups/Mac/Library"]])
        _ = nas(["GET /api/settings": #"{"values": {"app_files_keep": ["Backups/PC"]}}"#])
        went = try await client.indexAnyway(folder: "Backups/PC")
        XCTAssertFalse(went)
        XCTAssertEqual(asked, ["GET /api/settings"], "there already: nothing to save")
    }

    // ---------------------------------------------------------------- links that are over

    func testALinkThatWasTurnedOffSaysSo() throws {
        let now = try XCTUnwrap(Dates.parse("2026-12-25T10:00:00+00:00"))
        func words(_ json: String) throws -> String {
            let link: UploadLink = try decoded(#"{"id": 1, "folder": "In", "title": "Papers", "note": "", "ask_name": false, "max_bytes": 1, "created_at": "2026-12-01T10:00:00+00:00", "created_by": "Sam", "files": 0, "bytes": 0, "last_used": null, "live": false, "url": null\#(json)}"#)
            return UploadLinksView.ending(link, now: now)
        }
        XCTAssertTrue(try words(#", "expires_at": "2027-01-30T10:00:00+00:00", "revoked_at": "2026-12-20T10:00:00+00:00""#).hasPrefix("turned off "))
        XCTAssertTrue(try words(#", "expires_at": "2027-01-30T10:00:00+00:00", "revoked_at": "2026-12-20T10:00:00+00:00""#).contains("20"))
        // A NAS that doesn't say when: the day it would have ended is still to come, and isn't when it ended
        XCTAssertEqual(try words(#", "expires_at": "2027-01-30T10:00:00+00:00""#), "turned off")
        XCTAssertTrue(try words(#", "expires_at": "2026-12-15T10:00:00+00:00""#).hasPrefix("ended "))
        XCTAssertTrue(try words(#", "expires_at": "2026-12-15T10:00:00+00:00", "revoked_at": null"#).contains("15"))
    }

    // ---------------------------------------------------------------- names and new folders

    /// The NAS takes a blank off the end of a new name. "Old " opened and saved as it was isn't a new one.
    func testANameThatWasntTouchedIsLeftAlone() {
        XCTAssertNil(FilesExtra.newName("Old ", was: "Old "))
        XCTAssertEqual(FilesExtra.newName("Old", was: "Old "), "Old", "that blank was taken off on purpose")
        XCTAssertNil(FilesExtra.newName("  Old\n", was: "Old"))
        XCTAssertNil(FilesExtra.newName(" ", was: "Old"))
        XCTAssertEqual(FilesExtra.newName(" New ", was: "Old"), "New")
    }

    func testANewFolderSaysThatTheOneItGoesInIsBeingLookedAt() async throws {
        let client = nas(["POST /api/fs/folder": #"{"ok": true, "path": "Bills/2026"}"#])
        try await client.newFolder(in: "Bills", name: "2026", there: true)
        XCTAssertEqual(try sent("POST /api/fs/folder"), ["path": "Bills", "name": "2026", "there": true, "parents": false])
        try await client.newFolder(in: "Bills", name: "2026")
        XCTAssertEqual(try sent("POST /api/fs/folder"), ["path": "Bills", "name": "2026", "parents": true])
    }

    // ---------------------------------------------------------------- the activity log, and the account's own options

    func testEditsAreAChoiceOnANASThatKeepsThemApart() throws {
        func offered(_ version: String) throws -> Bool { ActivityView.choices(on: try config(version)).contains { $0.value == "edit" } }
        XCTAssertTrue(try offered(ServerConfig.repairs))
        XCTAssertFalse(try offered("0.26.0"))
        XCTAssertEqual(ActivityView.label("edit"), "Edited")
    }

    // ---------------------------------------------------------------- what the repairs changed for people, Ask and the menu

    func testDeletingAnAccountEndsItsLinksWhereItDoes() throws {
        for newer in ["0.23.18", "0.26.0", ServerConfig.repairs] {
            XCTAssertEqual(AccountsView.leaving(on: try config(newer)), "They're signed out everywhere, and the links they made stop working.", newer)
        }
        for older in [try config("0.23.17"), nil] {
            XCTAssertEqual(AccountsView.leaving(on: older), "They're signed out everywhere. Their share links keep working until they end.")
        }
    }

    func testTwoAccountsWithOnePrivateFolderAreTold() async throws {
        let client = nas(["GET /api/accounts": #"[{"id": 1, "name": "Ann", "role": "editor", "folders": [], "disabled": false, "same_folder": ["Ann."]}, {"id": 2, "name": "Bo", "role": "viewer"}]"#])
        let people = try await client.accounts()
        XCTAssertEqual(AccountsView.shared(people[0])?.hasPrefix("Has the same private folder as Ann., so each can open what the other keeps there."), true)
        XCTAssertNil(AccountsView.shared(people[1]))
    }

    func testTheYesToAChangeSaysOnWhichDayItsListWasMade() async throws {
        let plan = #""kind": "tag", "what": "last month's receipts", "target": "tax", "count": 1, "too_many": false, "ids": [4], "items": [], "folder": """#
        let client = nas(["POST /api/ask/plan": #"{"action": {\#(plan), "day": "2026-12-25"}}"#, "POST /api/ask/apply": #"{"done": 1, "errors": [], "message": "Tagged"}"#])
        let made = try await XCTUnwrapAsync(client.askPlan("tag last month's receipts as tax", folder: ""))
        _ = try await client.askApply("tag last month's receipts as tax", plan: made)
        XCTAssertEqual(try sent("POST /api/ask/apply"), ["text": "tag last month's receipts as tax", "ids": [4], "folder": "", "day": "2026-12-25"])
        // What's left of it, asked for on a later day, is still that day's
        var later = made
        later.day = "2026-12-26"
        XCTAssertEqual(made.left(by: later).day, "2026-12-25")
        // An older NAS names no day, and gets none
        var old = made
        old.day = nil
        _ = try await client.askApply("tag last month's receipts as tax", plan: old)
        XCTAssertEqual(try sent("POST /api/ask/apply"), ["text": "tag last month's receipts as tax", "ids": [4], "folder": ""])
    }

    func testTheUsualMenuIsTheNASsOwn() throws {
        XCTAssertEqual(MenuPlan.usualMenu(on: try config(ServerConfig.tidyMenus))["addons.group"], .flag(true))
        XCTAssertEqual(MenuPlan.usualMenu(on: try config("0.26.0"))["addons.group"], .flag(false))
        XCTAssertEqual(Options.usual(on: nil), Options.usual)
    }

    func testOnlyTheOlderNASHasNoAddressesOfOnesOwn() throws {
        let field = try XCTUnwrap(Options.sections.flatMap(\.fields).first { $0.key == "me.addresses" })
        XCTAssertEqual(field.since, "0.24.0")
        XCTAssertTrue(try config("0.24.0").isAtLeast("0.24.0"))
        XCTAssertFalse(try config("0.23.23").isAtLeast("0.24.0"))
    }
}

/// `XCTUnwrap` for something that's waited for.
private func XCTUnwrapAsync<T>(_ value: T?, file: StaticString = #filePath, line: UInt = #line) throws -> T { try XCTUnwrap(value, file: file, line: line) }
