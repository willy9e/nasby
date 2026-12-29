import SwiftUI
import XCTest
@testable import Nasby

/// Files' start folder, scanning, and what's done with many files at once.
@MainActor
final class FilesMoreTests: XCTestCase {
    /// A NAS that says what it's told to at each address, and nothing it has at any other.
    private final class Scripted: URLProtocol {
        static let says = Locked<[String: (status: Int, text: String)]>([:])
        static let asked = Locked<[String]>([])
        /// The names it was sent files under.
        static let named = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            Self.asked.value.append(url.path)
            let name = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "name" }?.value
            if let name { Self.named.value.append(name) }
            let said = Self.says.value[url.path] ?? (404, #"{"detail": "Not found"}"#)
            guard let http = HTTPURLResponse(url: url, statusCode: said.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(said.text.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private static let there: [String: (status: Int, text: String)] = [
        "/api/health": (200, #"{"ok": true, "version": "0.24.0"}"#),
        "/api/config": (200, #"{"version": "0.24.0", "me": {"owner": true, "name": "Owner", "role": "owner"}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []}"#),
        "/api/fs/upload": (200, #"{"path": "Documents/Lease.pdf"}"#),
    ]

    /// Somebody signed in to one that also says this.
    private func session(_ more: [String: (status: Int, text: String)] = [:]) -> Session {
        Scripted.says.value = Self.there.merging(more) { $1 }
        Scripted.asked.value = []
        Scripted.named.value = []
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Scripted.self]
        return Session(signedInTo: NasbyClient(base: URL(string: "http://\(UUID().uuidString.lowercased()).test:8484")!, token: "abc", session: URLSession(configuration: setup)))
    }

    private func folder() throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        return folder
    }

    /// Three wide and four high, white, with a black corner at the top left.
    private func picture() -> UIImage {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        return UIGraphicsImageRenderer(size: CGSize(width: 300, height: 400), format: format).image { context in
            UIColor.white.setFill()
            context.fill(CGRect(x: 0, y: 0, width: 300, height: 400))
            UIColor.black.setFill()
            context.fill(CGRect(x: 0, y: 0, width: 100, height: 100))
        }
    }

    private func until(_ line: UInt = #line, _ isSo: () -> Bool) async {
        for _ in 0..<200 where !isSo() { try? await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    // ------------------------------------------------------------ folders that are options

    func testAFolderThatIsAnOption() {
        XCTAssertEqual(FilesExtra.folder(typed: "Documents"), "Documents")
        XCTAssertEqual(FilesExtra.folder(typed: " /Documents/ Taxes /2026/ "), "Documents/Taxes/2026")
        XCTAssertNil(FilesExtra.folder(typed: ""))
        XCTAssertNil(FilesExtra.folder(typed: " / "))
        XCTAssertNil(FilesExtra.folder(typed: "Documents/../.."))
    }

    // ------------------------------------------------------------ many files at once

    func testEachFileIsAskedForAndARefusalDoesNotStopTheRest() async throws {
        var asked: [Int] = []
        let some = try await FilesExtra.each([1, 2, 3, 4]) { id in
            asked.append(id)
            if id == 2 { throw APIError.server(status: 400, message: "RAW photos aren't documents") }
            if id == 3 { throw APIError.notFound("not found") }
        }
        XCTAssertEqual(asked, [1, 2, 3, 4])
        XCTAssertEqual(some, .init(done: 2, left: [2, 3], why: "RAW photos aren't documents"))

        asked = []
        do {
            _ = try await FilesExtra.each([1, 2, 3]) { id in
                asked.append(id)
                throw APIError.unreachable("Your Nasby isn't answering.")
            }
            XCTFail("There's no NAS to ask")
        } catch {
            XCTAssertEqual(asked, [1], "Nobody is asked for the rest")
        }
        do {
            _ = try await FilesExtra.each([1, 2]) { _ in throw APIError.notAllowed("Only the owner may") }
            XCTFail("None of them would")
        } catch {
            XCTAssertEqual(error.localizedDescription, "Only the owner may")
        }
    }

    /// The NAS goes quiet over the third of four: what was done until then is told, and what wasn't stays selected.
    func testHowFarItCameIsToldWhenTheNASGoesQuiet() async throws {
        var asked: [Int] = []
        let some = try await FilesExtra.each([1, 2, 3, 4]) { id in
            asked.append(id)
            if id == 1 { throw APIError.notFound("not found") }
            if id == 3 { throw APIError.unreachable("Your Nasby isn't answering.") }
        }
        XCTAssertEqual(asked, [1, 2, 3], "Nobody is asked for the rest")
        XCTAssertEqual(some, .init(done: 1, left: [1, 3, 4], why: "Your Nasby isn't answering."))
    }

    func testWhatIsSaidOfManyFiles() {
        func queued(_ came: FilesExtra.EachResult) -> FilesExtra.BulkResult { FilesExtra.queued(came, one: "It's next.", then: "They're next.") }
        XCTAssertEqual(queued(.init(done: 3)), .init(words: "Queued 3 files. They're next."))
        XCTAssertEqual(queued(.init(done: 1)), .init(words: "Queued 1 file. It's next."))
        XCTAssertEqual(queued(.init(done: 1, left: [4, 5], why: "Gone")), .init(words: "Queued 1 of 3", why: "Gone", left: [4, 5]))
        XCTAssertEqual(FilesExtra.marked(2, sensitive: true, .blur), "Marked 2 files as sensitive: they're blurred now")
        XCTAssertEqual(FilesExtra.marked(1, sensitive: true, .hide), "Marked 1 file as sensitive: it's hidden now")
        XCTAssertEqual(FilesExtra.marked(2, sensitive: false, .blur), "Marked 2 files as not sensitive")
    }

    /// What can't be had back is said before a folder is locked or left out, in the web app's words.
    func testWhatIsGoneForGoodIsSaidOfAFolder() {
        XCTAssertEqual(FilesExtra.beforeLocking, """
            Nasby will forget what it knows of the files inside: they won't be in search, Ask, Home or alerts. The tags, details and \
            reminders you gave them, their places in albums and their earlier versions are gone for good, also if you stop locking the folder later.

            Its share links are turned off, and opening it asks for your password. The files themselves don't change.
            """)
        XCTAssertEqual(FilesExtra.beforeUnlocking, "Nasby will index it again, as new files. Type your Nasby password.")
        XCTAssertEqual(IndexedVolumesView.leavingOutWords, """
            Files already indexed in a folder you leave out drop out of search and Browse at the next scan. The tags, details and reminders \
            you gave them, their places in albums and their earlier versions are gone for good then, also if you take the folder back in. \
            Nothing on the disk changes.
            """)
        let note = SettingPart.drives.blocks.first { $0.title == "Folders to leave out" }?.note
        XCTAssertEqual(note?.hasPrefix(IndexedVolumesView.leavingOutWords), true, "in the settings too")
    }

    func testTheDetailsOfManyFilesSendOnlyWhatWasChosen() throws {
        var details = FilesExtra.BulkDetails()
        XCTAssertTrue(details.isEmpty)
        details.from = " Acme "
        details.dated = .on(try XCTUnwrap(Dates.day("2026-09-06")))
        details.due = .off
        XCTAssertEqual(details.apart, ["correspondent": "Acme", "doc_date": "2026-09-06", "expires": .null])
        XCTAssertNil(details.together([1, 2]), "That's asked a file at a time")
        details.docType = ""
        XCTAssertEqual(details.apart["doc_type"], "")

        details = .init(category: "Home", adding: ["lease"], removing: ["old", "lease"])
        XCTAssertTrue(details.apart.isEmpty)
        XCTAssertEqual(details.together([1, 2]), ["ids": [1, 2], "category": "Home", "add_tags": ["lease"], "remove_tags": ["old"]], "What's added isn't taken off as well")
    }

    // ------------------------------------------------------------ what add-ons do with a file

    private func config(_ addons: String?, me: String) throws -> ServerConfig {
        let text = #"{"version": "0.23.4", "me": \#(me), "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []\#(addons.map { #", "addons": \#($0)"# } ?? "")}"#
        return try NasbyClient.decode(Data(text.utf8))
    }

    func testWhichFilesAnAddonOffersSomethingOn() throws {
        var file = Item(id: 1, path: "a.pdf", name: "a.pdf", kind: "pdf")
        XCTAssertFalse(ItemPieces.Errand.allCases.contains { $0.suits(file) })
        file.title = "Order 1182 from Acme"
        XCTAssertTrue(ItemPieces.Errand.inventory.suits(file))
        file.docType = "Invoice"
        XCTAssertFalse(ItemPieces.Errand.invoice.suits(file), "Not without an amount")
        file.amount = 128.4
        XCTAssertTrue(ItemPieces.Errand.invoice.suits(file))

        var letter = Item(id: 2, path: "b.pdf", name: "Scan 12.pdf", kind: "pdf", summary: "The work history of Ann Li, for a job application.")
        XCTAssertTrue(ItemPieces.Errand.resume.suits(letter))
        letter.name = "Ann Li CV.pdf"
        XCTAssertFalse(ItemPieces.Errand.resume.suits(letter), "Nasby found that one by its name")
        letter.name = "cvs receipt.pdf"
        XCTAssertTrue(ItemPieces.Errand.resume.suits(letter))
    }

    func testAnAddonIsOfferedOnlyWhereItIsOnAndToWhomItIsFor() throws {
        let bill = Item(id: 1, path: "a.pdf", name: "a.pdf", kind: "pdf", docType: "invoice", amount: 20)
        let both = #"[{"id": "household"}, {"id": "business"}]"#
        let owner = #"{"name": "", "role": "owner", "owner": true}"#, editor = #"{"name": "Ann", "role": "editor", "owner": false}"#
        XCTAssertEqual(ItemPieces.errands(for: bill, with: try config(both, me: owner)), [.invoice, .inventory])
        XCTAssertEqual(ItemPieces.errands(for: bill, with: try config(both, me: editor)), [.inventory])
        XCTAssertEqual(ItemPieces.errands(for: bill, with: try config(both, me: #"{"name": "Bo", "role": "viewer", "owner": false}"#)), [])
        XCTAssertEqual(ItemPieces.errands(for: bill, with: try config("[]", me: owner)), [])
        XCTAssertEqual(ItemPieces.errands(for: bill, with: try config(nil, me: owner)), [], "It isn't known which it has")
    }

    func testSomethingOwnedGoesToTheNasAsItWasFilledIn() throws {
        let read: InventoryEntry = try NasbyClient.decode(Data(#"""
            {"name": "Drill", "brand": "Acme", "price": 128.4, "purchased": "2026-09-06", "serial": "", "model": "D-20", "warranty_until": null, "files": [7]}
            """#.utf8))
        var entry = ItemPieces.Owned(read)
        entry.room = " Garage "
        XCTAssertEqual(entry.body(from: 7), ["name": "Drill", "category": "", "brand": "Acme", "model": "D-20", "serial": "", "room": "Garage", "price": "128.40",
                                             "purchased": "2026-09-06", "warranty_until": .null, "notes": "", "files": [7]])
        entry.price = ""
        guard case .o(let free) = entry.body(from: 7) else { return XCTFail("No price is fine") }
        XCTAssertEqual(free["price"], .null)
        entry.price = "about 20"
        XCTAssertNil(entry.body(from: 7))
    }

    // ------------------------------------------------------------ what a scan is called and where it goes

    func testAScanIsNamedAsTheWebNamesOne() throws {
        let made = try XCTUnwrap(DateComponents(calendar: Calendar(identifier: .gregorian), year: 2026, month: 9, day: 6, hour: 14, minute: 5).date)
        XCTAssertEqual(ScanDraft.name(nil, pattern: "", made: made), "Scan 2026-09-06 14.05")
        XCTAssertEqual(ScanDraft.name(nil, pattern: "{date} Scan", made: made), "2026-09-06 Scan")
        XCTAssertEqual(ScanDraft.name("Lease 3/4?", pattern: "{date} Scan", made: made), "Lease 3 4", "What the NAS doesn't take in a name is left out")
        XCTAssertEqual(ScanDraft.name("Lease.PDF", pattern: "", made: made), "Lease")
        XCTAssertEqual(ScanDraft.name(" . ", pattern: "{date} Scan", made: made), "Scan 2026-09-06 14.05")
        XCTAssertEqual(ScanDraft.name(String(repeating: "a", count: 200), pattern: "", made: made).count, 120)
        XCTAssertEqual(ScanDraft.name(String(repeating: "字", count: 200), pattern: "", made: made).utf8.count, 240, "The NAS's disks count in bytes")
    }

    func testWhereAScanGoesWhenNobodySaysWhere() {
        XCTAssertEqual(ScanDraft.place(folder: "", isFiled: true), .inbox)
        XCTAssertEqual(ScanDraft.place(folder: "", isFiled: false), .folder("Scans"))
        XCTAssertEqual(ScanDraft.place(folder: "/Documents/Paper/", isFiled: true), .folder("Documents/Paper"))
        XCTAssertEqual(ScanDraft.place(folder: "Documents", isFiled: false), .folder("Documents"))
    }

    func testWhatIsSaidOfAScan() {
        XCTAssertEqual(Uploads.saved(1, at: "Documents/Lease.pdf", isInbox: false), "Saved 1 page to Documents/Lease.pdf")
        XCTAssertEqual(Uploads.saved(3, at: "Inbox/Lease.pdf", isInbox: true), "Saved 3 pages to Inbox/Lease.pdf. Nasby will make it searchable and suggest where it goes.")
        XCTAssertEqual(Uploads.unsaved(1, pages: 2), "A scan of 2 pages isn't saved yet.")
        XCTAssertEqual(Uploads.unsaved(2, pages: 5), "2 scans aren't saved yet.")
    }

    // ------------------------------------------------------------ a page and its corners

    func testACornerStaysWhereItLeavesAPage() {
        let whole = ScanPicture.whole
        XCTAssertTrue(ScanPicture.isPage(whole))
        XCTAssertEqual(ScanPicture.moving(0, of: whole, to: CGPoint(x: 0.2, y: 0.1))[0], CGPoint(x: 0.2, y: 0.1))
        XCTAssertEqual(ScanPicture.moving(2, of: whole, to: CGPoint(x: 1.4, y: 0.9))[2], CGPoint(x: 1, y: 0.9), "Not out of the photo")
        XCTAssertEqual(ScanPicture.moving(0, of: whole, to: CGPoint(x: 0.9, y: 0.9)), whole, "Past the line between its neighbors there's no page left")
        XCTAssertEqual(ScanPicture.moving(0, of: whole, to: CGPoint(x: 0.98, y: 0.01)), whole, "Nor on top of the next one")
        XCTAssertEqual(ScanPicture.share(whole), 1, accuracy: 0.0001)
    }

    func testACornerTurnsWithItsPage() {
        let place = CGPoint(x: 0.25, y: 0)
        XCTAssertEqual(ScanPicture.turning(place, by: 90), CGPoint(x: 1, y: 0.25))
        XCTAssertEqual(ScanPicture.turning(place, by: 180), CGPoint(x: 0.75, y: 1))
        XCTAssertEqual(ScanPicture.turning(place, by: 270), CGPoint(x: 0, y: 0.75))
        for turned in [0, 90, 180, 270] {
            XCTAssertEqual(ScanPicture.turning(ScanPicture.turning(place, by: turned), by: (360 - turned) % 360), place)
            XCTAssertTrue(ScanPicture.isPage(ScanPicture.whole.map { ScanPicture.turning($0, by: turned) }))
        }
    }

    func testAPageIsLaidFlatAndTurned() throws {
        let photo = try folder().appendingPathComponent("photo.jpg"), kept = try folder().appendingPathComponent("kept.jpg")
        try XCTUnwrap(picture().jpegData(compressionQuality: 1)).write(to: photo)
        try ScanPicture.keep(photo, at: kept)
        let page = try ScanPicture.page(kept), turned = try ScanPicture.page(kept, turned: 90, look: .gray)
        XCTAssertEqual([page.width, page.height], [300, 400])
        XCTAssertEqual([turned.width, turned.height], [400, 300])
        XCTAssertEqual(turned.bitsPerPixel, 8, "A page without color is kept as one")
        let half = try ScanPicture.page(kept, corners: [CGPoint(x: 0, y: 0), CGPoint(x: 1, y: 0), CGPoint(x: 1, y: 0.5), CGPoint(x: 0, y: 0.5)])
        XCTAssertEqual(Double(half.width) / Double(half.height), 1.5, accuracy: 0.05)
        let small = try ScanPicture.page(kept, side: 100)
        XCTAssertEqual([small.width, small.height], [75, 100])
    }

    /// A sheet lying askew on a table of planks, each as straight as the sheet is.
    func testThePageIsFoundNotAPlankOfTheTable() throws {
        let photo = try folder().appendingPathComponent("table.jpg"), size = CGSize(width: 900, height: 1200)
        let corners = [CGPoint(x: 0.23, y: 0.13), CGPoint(x: 0.89, y: 0.19), CGPoint(x: 0.8, y: 0.88), CGPoint(x: 0.15, y: 0.8)]
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let table = UIGraphicsImageRenderer(size: size, format: format).image { context in
            for (number, top) in stride(from: 0, to: size.height, by: 240).enumerated() {
                UIColor(red: number.isMultiple(of: 2) ? 0.42 : 0.3, green: 0.25, blue: 0.16, alpha: 1).setFill()
                context.fill(CGRect(x: 0, y: top, width: size.width, height: 240))
            }
            let sheet = UIBezierPath()
            for (number, corner) in corners.enumerated() {
                let place = CGPoint(x: corner.x * size.width, y: corner.y * size.height)
                if number == 0 { sheet.move(to: place) } else { sheet.addLine(to: place) }
            }
            sheet.close()
            UIColor(white: 0.98, alpha: 1).setFill()
            sheet.fill()
        }
        try XCTUnwrap(table.jpegData(compressionQuality: 0.9)).write(to: photo)

        let light = try XCTUnwrap(ScanPicture.Light(of: photo))
        XCTAssertGreaterThan(light.difference(corners), 0.5)
        XCTAssertLessThan(light.difference([CGPoint(x: 0, y: 0.8), CGPoint(x: 1, y: 0.8), CGPoint(x: 1, y: 1), CGPoint(x: 0, y: 1)]), 0, "A plank")
        XCTAssertEqual(light.difference(ScanPicture.whole), 0, "There's nothing around it to be lighter than")
        XCTAssertTrue(ScanPicture.isInside(CGPoint(x: 0.5, y: 0.5), corners))
        XCTAssertFalse(ScanPicture.isInside(CGPoint(x: 0.2, y: 0.1), corners))
        // More than once: the simulator's finder doesn't always say the same. No page at all is an answer
        // too, for then the corners are put right by hand.
        for _ in 0..<4 {
            for (found, corner) in zip(ScanPicture.edges(in: photo) ?? corners, corners) {
                XCTAssertEqual(found.x, corner.x, accuracy: 0.03)
                XCTAssertEqual(found.y, corner.y, accuracy: 0.03)
            }
        }
    }

    func testAPageIsAsWideOnPaperAsTheNASTakesItToBe() {
        XCTAssertEqual(DocumentScanner.Coordinator.dots(2550), 300)
        XCTAssertEqual(DocumentScanner.Coordinator.dots(600), 150)
        XCTAssertEqual(DocumentScanner.Coordinator.dots(5000), 400)
    }

    // ------------------------------------------------------------ a scan that's looked over

    func testAScanIsKeptWhileItIsLookedOver() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans), sign = Offline.mark("abc")
        let desk = ScanDesk(.camera, in: "Documents", with: session(), scans: scans, uploads: uploads)
        XCTAssertTrue(scans.drafts(of: "nas owner", signIn: sign).isEmpty, "Nothing was scanned yet")
        try await desk.take(2) { _ in picture() }
        XCTAssertEqual(desk.pages.count, 2)
        XCTAssertEqual(desk.number, 1)
        desk.turn(desk.pages[1])
        desk.name = "Lease"

        // The app was closed, and is opened again
        let found = try XCTUnwrap(scans.drafts(of: "nas owner", signIn: sign).first)
        XCTAssertTrue(scans.all(of: "nas owner", signIn: sign).isEmpty, "There's nothing to send yet")
        let again = ScanDesk(found, with: session(), scans: scans, uploads: uploads)
        XCTAssertEqual(again.pages.map(\.turned), [0, 90])
        XCTAssertEqual(again.name, "Lease")
        XCTAssertEqual(again.place, .folder("Documents"))
        let shown = await again.picture(of: again.pages[1], look: .color, side: 200)
        XCTAssertEqual(shown?.size.width, 200)

        again.remove(again.pages[0])
        XCTAssertEqual(again.pages.map(\.turned), [90])
        again.remove(again.pages[0])
        XCTAssertTrue(scans.drafts(of: "nas owner", signIn: sign).isEmpty)
    }

    func testAScanThatWasLookedOverIsSent() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans), sign = Offline.mark("abc")
        let desk = ScanDesk(.photos, in: "Documents", with: session(), scans: scans, uploads: uploads)
        try await desk.take(2) { _ in picture() }
        desk.name = "Lease"
        try await desk.save()
        await until { !uploads.busy }
        XCTAssertEqual(uploads.summary, "Saved 2 pages to Documents/Lease.pdf")
        XCTAssertTrue(scans.drafts(of: "nas owner", signIn: sign).isEmpty)
        XCTAssertTrue(scans.all(of: "nas owner", signIn: sign).isEmpty)
    }

    /// A folder at the top of the NAS is made by the NAS alone, and only for a scan it puts together itself.
    func testAScanMakesTheFolderItGoesTo() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        let desk = ScanDesk(.photos, in: "Paper", with: session([
            "/api/fs/upload": (400, #"{"detail": "Upload into an existing folder"}"#),
            "/api/capture/page": (200, #"{"id": "p1"}"#),
            "/api/capture/save": (200, #"{"path": "Paper/Lease.pdf", "pages": 2, "inbox": false}"#),
        ]), scans: scans, uploads: uploads)
        try await desk.take(2) { _ in picture() }
        try await desk.save()
        await until { !uploads.busy }
        XCTAssertEqual(uploads.summary, "Saved 2 pages to Paper/Lease.pdf")
        XCTAssertEqual(Scripted.asked.value.filter { $0.hasPrefix("/api/capture") }, ["/api/capture/page", "/api/capture/page", "/api/capture/save"])
    }

    /// Such a folder isn't there for the second scan either, when the NAS couldn't put the first one in it.
    func testEveryScanMayMakeTheFolderItGoesTo() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        for name in ["Lease.pdf", "Offer.pdf"] {
            let pdf = try DocumentScanner.Coordinator.pdf(of: 1) { _ in picture() }
            try scans.keep(pdf, as: .init(name: name, folder: "Paper", who: "nas owner"))
        }
        uploads.belong(to: "nas owner", by: "abc", with: session([
            "/api/fs/upload": (400, #"{"detail": "Upload into an existing folder"}"#),
            "/api/capture/page": (200, #"{"id": "p1"}"#),
            "/api/capture/save": (500, #"{"detail": "Something went wrong"}"#),
        ]))
        await until { !uploads.busy }
        XCTAssertEqual(uploads.failed.map(\.why), ["Something went wrong", "Something went wrong"])
        XCTAssertEqual(scans.all(of: "nas owner", signIn: nil).count, 2)
    }

    /// The folder was open when they were picked, so it was there: it has been moved, renamed or deleted since. Made
    /// again, it had only them in it, and what belongs with them was elsewhere.
    func testWhatWasPickedDoesntMakeItsFolderAgain() async throws {
        let uploads = Uploads(scans: Scans(root: try folder())), file = try folder().appendingPathComponent("Lease.pdf")
        try Data("lease".utf8).write(to: file)
        for (said, why) in [("Upload into an existing folder", "That folder isn't there any more. It may have been moved or renamed."),
                            ("That's in a locked folder", "That's in a locked folder")] {
            uploads.send(files: [file], to: "Documents/Home", with: session([
                "/api/fs/upload": (400, #"{"detail": "\#(said)"}"#),
                "/api/fs/folder": (200, #"{"path": "Documents/Home"}"#),
            ]))
            await until { !uploads.busy }
            XCTAssertEqual(uploads.failed.map(\.why), [why])
            XCTAssertEqual(Scripted.asked.value.filter { $0.hasPrefix("/api/fs/") }, ["/api/fs/upload"])
            uploads.dismissFailures()
        }
    }

    /// One that there was no room to keep is a scan all the same.
    func testAScanThatCouldNotBeKeptMakesItsFolder() async throws {
        let uploads = Uploads(scans: Scans(root: URL(fileURLWithPath: "/dev/null/scans"))), pdf = try folder().appendingPathComponent("Lease.pdf")
        try Data("scan".utf8).write(to: pdf)
        XCTAssertFalse(uploads.send(scan: pdf, to: "Documents/Paper", with: session([
            "/api/fs/upload": (400, #"{"detail": "Upload into an existing folder"}"#),
            "/api/fs/folder": (200, #"{"path": "Documents/Paper"}"#),
        ])))
        await until { !uploads.busy }
        XCTAssertEqual(Scripted.asked.value.filter { $0.hasPrefix("/api/fs/") }, ["/api/fs/upload", "/api/fs/folder", "/api/fs/upload"])
    }

    /// Its photos were still being read when it was put aside, for an account that has its scans saved right after that.
    func testAScanThatWasPutAsideIsNotSent() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        let desk = ScanDesk(.photos, in: "Documents", with: session(), scans: scans, uploads: uploads)
        try await desk.take(2) { _ in picture() }
        desk.leave()
        let isSent = try await desk.save()
        XCTAssertFalse(isSent)
        XCTAssertFalse(uploads.busy)
        XCTAssertEqual(scans.drafts(of: "nas owner", signIn: Offline.mark("abc")).first?.draft?.pages.count, 2)
    }

    /// The session ended while the PDF was being made. Whoever is signed in by then doesn't get it.
    func testAScanWaitsForWhoeverMadeIt() throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans), pdf = try folder().appendingPathComponent("Lease.pdf")
        try Data("scan".utf8).write(to: pdf)
        let draft = Scans.Scan(name: "", folder: "Documents", signIn: Offline.mark("before"), draft: ScanDraft())
        XCTAssertTrue(uploads.send(scan: pdf, to: "Documents", pages: 2, of: draft, with: session()))
        XCTAssertFalse(uploads.busy)
        XCTAssertTrue(scans.all(of: "nas ann", signIn: Offline.mark("abc")).isEmpty)
        XCTAssertEqual(scans.all(of: "nas owner", signIn: Offline.mark("before")).map(\.name), ["Lease.pdf"])
    }

    /// Where a scan went is said for a few seconds, also when it had to wait for what went wrong with another file.
    func testWhatWasSavedIsNotSaidForGood() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans), session = session()
        let desk = ScanDesk(.photos, in: "Documents", with: session, scans: scans, uploads: uploads)
        try await desk.take(1) { _ in picture() }
        uploads.send(files: [try folder().appendingPathComponent("gone.pdf")], to: "Documents", with: session)
        try await desk.save()
        await until { !uploads.busy }
        XCTAssertEqual(uploads.failed.map(\.job.name), ["gone.pdf"])
        uploads.dismissFailures()
        XCTAssertEqual(uploads.summary, "Saved 1 page to Documents/Lease.pdf")
        await until { uploads.summary == nil }
    }

    /// The address of a file has its "ü" in two pieces. The NAS keeps a name as it's sent, and looks for it as it's typed.
    /// What worked in part isn't told as if nothing had.
    func testAnAlertAboutAPartHasATitleOfItsOwn() {
        let part = Problem.parts(of: Problem.titled("Moved 3; 2 couldn't move", "It isn't there any more."))
        XCTAssertEqual(part.title, "Moved 3; 2 couldn't move")
        XCTAssertEqual(part.words, "It isn't there any more.")
        XCTAssertEqual(Problem.parts(of: "Your Nasby isn't answering.").title, "That didn't work")
        XCTAssertEqual(Problem.parts(of: "One\nTwo").words, "One\nTwo", "The NAS's own line breaks stay")
    }

    /// Those that are called what was typed come first, and what's only somewhere in one of them last.
    func testAFolderIsFoundByAPartOfItsName() {
        let all = ["Audiobooks", "Audiobooks/The Quiet Shore", "Documents", "Documents/Home", "Documents/M\u{fc}ller", "Photos", "Photos/2026", "Photos/2026/Home"]
        XCTAssertEqual(FolderPicker.found(by: "ho", among: all),
                       ["Documents/Home", "Photos/2026/Home", "Audiobooks/The Quiet Shore", "Photos", "Photos/2026"])
        XCTAssertEqual(FolderPicker.found(by: "Mu\u{308}l", among: all), ["Documents/M\u{fc}ller"], "However the \"ü\" is written")
        XCTAssertEqual(FolderPicker.found(by: "muller", among: all), ["Documents/M\u{fc}ller"])
        XCTAssertEqual(FolderPicker.found(by: "documents/h", among: all), ["Documents/Home"])
        XCTAssertEqual(FolderPicker.found(by: "ho", among: all, but: ["Photos"]), ["Documents/Home", "Audiobooks/The Quiet Shore"], "It can't go into itself")
        XCTAssertEqual(FolderPicker.found(by: "zebra", among: all), [])
    }

    /// Somebody who is kept to two folders, and the list that the NAS has for her.
    private static let mira = #""name": "Mira", "role": "viewer", "owner": false, "folders": ["Kids", "Family/Garden"], "home": "Users/mira""#
    private static let miras = #"["Kids", "Kids/Homework", "Kids/Homework/Math"]"#

    /// She's signed in to a NAS with switches, or without `rights` to one from before there were any. At the top it lists only the way down
    /// for her, and doesn't say of those folders whether they're locked.
    private func kept(_ rights: String?, folders: (status: Int, text: String) = (200, miras)) async -> Session {
        await signedIn(mira: Self.mira, rights, lists: ["Family", "Kids", "Users"], locked: nil, folders: folders)
    }

    private func signedIn(mira: String, _ rights: String?, lists: [String], locked: Bool?, folders: (status: Int, text: String) = (200, "[]")) async -> Session {
        let me = "{\(mira)\(rights.map { #", "rights": \#($0)"# } ?? "")}", version = rights == nil ? "0.26.0" : "0.27.0"
        let all = lists.map { #"{"name": "\#($0)", "files": 3, "bytes": 1000\#(locked.map { #", "locked": \#($0)"# } ?? "")}"# }.joined(separator: ", ")
        let session = session(["/api/config": (200, #"{"version": "\#(version)", "me": \#(me), "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []}"#),
                               "/api/browse": (200, #"{"path": "", "folders": [\#(all)], "files": []}"#), "/api/folders": folders])
        await session.refreshConfig()
        return session
    }

    private func fields(_ view: UIView) -> [UITextField] { (view as? UITextField).map { [$0] } ?? view.subviews.flatMap(fields) }

    /// "Find a folder" looks inside the folders that somebody is kept to as well. An older NAS has no list for them, and isn't asked for one.
    func testFindAFolderLooksInsideTheOnesAnAccountIsKeptTo() async throws {
        for (rights, found) in [(#"["add", "organize"]"#, 2), (nil, 1)] {
            let session = await kept(rights)
            let window = try show(UIHostingController(rootView: FolderPicker(title: "Move to") { _ in }.environment(session)))
            window.makeKey()
            // On a wide page the rows stand in two lists beside each other
            func lists(_ view: UIView) -> [UICollectionView] { (view as? UICollectionView).map { [$0] } ?? view.subviews.flatMap(lists) }
            func rows() -> Int { lists(window).flatMap { list in (0..<list.numberOfSections).map(list.numberOfItems) }.reduce(0, +) }
            await until { rows() == 3 && !self.fields(window).isEmpty }
            let field = try XCTUnwrap(fields(window).first)
            XCTAssertTrue(field.becomeFirstResponder())
            field.insertText("homework")
            for _ in 0..<60 where rows() != found { try await Task.sleep(for: .milliseconds(50)) }
            // Homework and what's in it, or the one row that says nothing was found
            XCTAssertEqual(rows(), found, rights ?? "without switches")
            try await Task.sleep(for: .milliseconds(200))
            XCTAssertEqual(Scripted.asked.value.contains("/api/folders"), rights != nil)
        }
    }

    /// Its own folders come first, and each is there once, byte for byte. The NAS's list leaves some of them out, and has others twice.
    func testTheFoldersToFindOneAmong() async throws {
        let split = "Bu\u{308}cher", whole = "B\u{FC}cher", list = #"["Kids", "\#(whole)", "\#(split)", "Kids/Homework"]"#
        func found(_ rights: String?, _ change: (inout Me) -> Void = { _ in }) async throws -> [String] {
            let session = await kept(rights, folders: (200, list))
            var me = try XCTUnwrap(session.config?.me)
            change(&me)
            return try await XCTUnwrap(session.client).folders(for: me, deep: 4)
        }
        var all = try await found(#"["add"]"#) { $0.folders = ["Kids", "Family/Garden", split] }
        XCTAssertEqual(all.map(\.onDisk), ["Kids", "Family/Garden", split, "Users/mira", whole, "Kids/Homework"].map(\.onDisk))
        all = try await found(nil)
        XCTAssertEqual(all, ["Kids", "Family/Garden", "Users/mira"])
        // Whoever has it all goes by the NAS's list, on either NAS
        for rights in [#"["add"]"#, nil] {
            all = try await found(rights) { $0.folders = [] }
            XCTAssertEqual(all.map(\.onDisk), ["Kids", whole, split, "Kids/Homework"].map(\.onDisk))
        }
    }

    /// What's in the private folder isn't in that list either, so for them it isn't said that all is looked through.
    func testWhatIsSaidWhereNoFolderIsFound() async throws {
        let usual = "Nasby looks through folders up to four deep. Walk down to one that's deeper."
        for (rights, words) in [(#"["add"]"#, "Not every folder is found this way. Walk down to one that isn't here."), (nil, usual)] {
            var me = await kept(rights).config?.me
            XCTAssertEqual(FolderPicker.elsewhere(for: me), words)
            me?.folders = []
            XCTAssertEqual(FolderPicker.elsewhere(for: me), usual)
        }
        XCTAssertEqual(FolderPicker.elsewhere(for: nil), usual)
    }

    /// The search's filters go by the same folders, and by the account's own ones where the NAS has no answer.
    func testTheFiltersKnowTheFoldersInsideTheOnesAnAccountIsKeptTo() async throws {
        let on = #"["add", "organize"]"#, sent = "kids/homework"
        for (rights, status, typed, meant) in [(on, 200, sent, "Kids/Homework"), (on, 500, "kids", "Kids"), (nil, 200, "kids", "Kids"), (nil, 200, sent, sent)] {
            let session = await kept(rights, folders: (status, Self.miras))
            var asked: FullSearch?
            let sheet = SearchFiltersSheet(FullSearch(), facets: nil, ways: SearchWays(sort: .relevance, limit: 50, exact: false)) { asked = $0 }
            let window = try show(UIHostingController(rootView: sheet.environment(session)))
            window.makeKey()
            func field() -> UITextField? { fields(window).first { ($0.placeholder ?? $0.attributedPlaceholder?.string)?.hasPrefix("e.g. Documents") == true } }
            func bar(_ one: UIViewController?) -> UINavigationItem? {
                guard let one else { return nil }
                return (one as? UINavigationController)?.topViewController?.navigationItem ?? one.children.lazy.compactMap { bar($0) }.first
            }
            await until { field() != nil }
            let folder = try XCTUnwrap(field())
            XCTAssertTrue(folder.becomeFirstResponder())
            folder.insertText(typed)
            for _ in 0..<60 where asked?.folder != meant {
                try await Task.sleep(for: .milliseconds(50))
                let done = try XCTUnwrap(bar(window.rootViewController)?.trailingItemGroups.flatMap(\.barButtonItems).first)
                if let action = done.primaryAction { action.performWithSender(nil, target: nil) } else { _ = UIApplication.shared.sendAction(try XCTUnwrap(done.action), to: done.target, from: done, for: nil) }
            }
            XCTAssertEqual(asked?.folder, meant, rights ?? "without switches")
            try await Task.sleep(for: .milliseconds(200))
            XCTAssertEqual(Scripted.asked.value.contains("/api/folders"), rights != nil)
        }
    }

    // ------------------------------------------------------------ what's offered of a folder in Browse

    private let whole = ["Rename", "Move", "Share folder", "Share a link\u{2026}", "Move to Trash"]

    /// What's in the menu of each folder that Browse lists there. One that has none isn't among them.
    private func menus(at path: String = "", for session: Session) async throws -> [[String]] {
        let page = TabPages(router: Router()) { BrowseView(path: path) }.environment(TabRowState()).environment(session)
        let window = try show(UIHostingController(rootView: page))
        window.makeKey()
        // A wide page isn't a List: what Browse shows scrolls all the same
        func list(_ view: UIView) -> UIScrollView? {
            if let one = view as? UIScrollView, one.bounds.height > 200 { return one }
            return view.subviews.lazy.compactMap(list).first
        }
        func tiles(_ view: UIView) -> [UIButton] { (view as? UIButton).map { $0.menu == nil ? [] : [$0] } ?? view.subviews.flatMap(tiles) }
        await until { list(window).map { !tiles($0).isEmpty } == true }
        try await Task.sleep(for: .milliseconds(300))
        var all: [[String]] = []
        for tile in tiles(try XCTUnwrap(list(window))) {
            // SwiftUI fills a menu as it's opened
            let touch = try XCTUnwrap(tile.contextMenuInteraction), open = NSSelectorFromString("_presentMenuAtLocation:")
            guard touch.responds(to: open) else { throw XCTSkip("There's no way any more to open a menu without a finger") }
            typealias Open = @convention(c) (NSObject, Selector, CGPoint) -> Void
            unsafeBitCast(touch.method(for: open), to: Open.self)(touch, open, CGPoint(x: 5, y: 5))
            await until { tile.menu?.children.isEmpty == false }
            all.append(tile.menu?.children.map(\.title) ?? [])
            touch.dismissMenu()
            try await Task.sleep(for: .milliseconds(500))
        }
        return all
    }

    /// Under another name a folder that somebody is kept to wouldn't be theirs any more, and the NAS says no to that. Moving it into another of
    /// theirs is fine, and so is the Trash. The folders in it get new names as they like.
    func testTheFolderAnAccountIsKeptToKeepsItsName() async throws {
        let on = #"["add", "organize", "delete", "share"]"#
        var there = try await menus(for: await kept(on))
        XCTAssertEqual(there, [Array(whole.dropFirst())], "Kids alone has a menu, the others are the way down")
        there = try await menus(at: "Kids", for: await signedIn(mira: Self.mira, on, lists: ["Homework"], locked: false))
        XCTAssertEqual(there, [whole])
        there = try await menus(for: await kept(nil))
        XCTAssertEqual(there, [["Share folder"]], "An older NAS lets her do nothing else")
    }

    /// Everybody's private folders can be in a folder of the house, here in Family. Nobody but whoever runs Nasby gives that one another name
    /// or place, deletes or shares it. An older NAS says so itself, as it did.
    func testTheFolderWithEverybodysPrivateOnesStaysAsItIs() async throws {
        let mira = #""name": "Mira", "role": "editor", "owner": false, "folders": [], "home": "Family/Users/mira""#
        let on = #"["add", "organize", "delete", "share"]"#
        for (who, rights, offered) in [(mira, on, 1), (mira + #", "admin": true"#, on, 2), (mira, nil, 2)] {
            let there = try await menus(for: await signedIn(mira: who, rights, lists: ["Fam", "Family"], locked: false))
            XCTAssertEqual(there.map { $0.filter(whole.contains) }, Array(repeating: whole, count: offered), "\(who) \(rights ?? "without switches")")
        }
    }

    func testANameIsSentAsItIsTyped() async throws {
        let uploads = Uploads(scans: Scans(root: try folder())), file = try folder().appendingPathComponent("Pr\u{fc}fung.pdf")
        try Data("scan".utf8).write(to: file)
        uploads.send(files: [file], to: "Documents", with: session())
        await until { !uploads.busy }
        XCTAssertEqual(Scripted.named.value.map { Array($0.unicodeScalars) }, [Array("Pr\u{fc}fung.pdf".unicodeScalars)])
    }

    func testAScanThatIsNotWantedIsGone() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans), sign = Offline.mark("abc")
        let desk = ScanDesk(.camera, in: nil, with: session(), scans: scans, uploads: uploads)
        try await desk.take(1) { _ in picture() }
        desk.leave()
        XCTAssertEqual(scans.drafts(of: "nas owner", signIn: sign).count, 1)
        desk.throwAway()
        desk.name = "Lease"
        XCTAssertTrue(uploads.unsaved.isEmpty)
        XCTAssertTrue(scans.drafts(of: "nas owner", signIn: sign).isEmpty, "Also when its name was still being typed")
    }

    func testAScanThatWasPutOffComesUpAgainWhenTheAppIsOpened() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans), session = session()
        let desk = ScanDesk(.camera, in: nil, with: session, scans: scans, uploads: uploads)
        desk.open()
        try await desk.take(1) { _ in picture() }
        uploads.belong(to: "nas owner", by: "abc", with: session)
        XCTAssertTrue(uploads.unsaved.isEmpty, "It's on the screen")
        desk.leave()
        uploads.belong(to: "nas owner", by: "abc", with: session)
        XCTAssertEqual(uploads.unsaved.count, 1)
        uploads.putOffUnsaved()
        uploads.belong(to: "nas owner", by: "abc", with: session)
        XCTAssertTrue(uploads.unsaved.isEmpty, "Not now")
        XCTAssertEqual(uploads.later.count, 1, "The menus lead back to it")
        XCTAssertNotNil(uploads.staying(of: "nas owner", by: "abc"))
        uploads.appIsOpened()
        uploads.belong(to: "nas owner", by: "abc", with: session)
        XCTAssertEqual(uploads.unsaved.count, 1)
        XCTAssertTrue(uploads.later.isEmpty)

        // Taken up again out of a menu, and saved for good or not at all
        uploads.putOffUnsaved()
        let again = ScanDesk(try XCTUnwrap(uploads.later.last), with: session, scans: scans, uploads: uploads)
        again.open()
        XCTAssertTrue(uploads.later.isEmpty)
        again.throwAway()
        XCTAssertNil(uploads.staying(of: "nas owner", by: "abc"))
    }
}
