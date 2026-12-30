import PhotosUI
import SwiftUI
import XCTest
@testable import Nasby

/// Sending files and scans, and what the Files extension goes by.
@MainActor
final class FilesFixTests: XCTestCase {
    /// A NAS that says what it's told to at each address, and isn't there for any other.
    private final class Scripted: URLProtocol {
        static let says = Locked<[String: (status: Int, text: String)]>([:])
        static let asked = Locked<[String]>([])
        /// After its answer at one of these it's gone.
        static let once = Locked<Set<String>>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            Self.asked.value.append(url.path)
            guard let said = Self.says.value[url.path],
                  let http = HTTPURLResponse(url: url, statusCode: said.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
                return
            }
            if Self.once.value.remove(url.path) != nil { Self.says.value = [:] }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(said.text.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private static let there: [String: (status: Int, text: String)] = [
        "/api/health": (200, #"{"ok": true, "version": "0.24.0"}"#),
        "/api/config": (200, #"{"version": "0.24.0", "me": {"owner": true, "name": "Owner", "role": "owner"}, "immich": false, "inbox": "Scans", "categories": [], "thumb_exts": []}"#),
        "/api/fs/upload": (200, #"{"path": "Documents/Scan.pdf", "bytes": 4}"#),
    ]

    /// One with a "Scan.pdf" in Documents already, four bytes long. This is what's in it.
    private static func thereWithScan(_ text: String) -> [String: (status: Int, text: String)] {
        there.merging([
            "/api/browse": (200, #"{"path": "Documents", "folders": [], "files": [{"id": 7, "path": "Documents/Scan.pdf", "name": "Scan.pdf", "size": 4}]}"#),
            "/api/file/7": (200, text),
        ]) { $1 }
    }

    /// One at an address of its own, so that what's remembered of one isn't of the next.
    private func nas(_ says: [String: (status: Int, text: String)], at base: URL? = nil, token: String = "abc") -> NasbyClient {
        Scripted.says.value = says
        Scripted.asked.value = []
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Scripted.self]
        return NasbyClient(base: base ?? URL(string: "http://\(UUID().uuidString.lowercased()).test:8484")!, token: token, session: URLSession(configuration: setup))
    }

    private func folder() throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        return folder
    }

    /// As the scanner leaves one. Four bytes long.
    private func pdf(_ name: String = "Scan 2026-12-23 14.05.pdf") throws -> URL {
        let file = try folder().appendingPathComponent(name)
        try Data("scan".utf8).write(to: file)
        return file
    }

    private func isThere(_ file: URL) -> Bool { FileManager.default.fileExists(atPath: file.path) }

    private func emptyDefaults(_ name: String = #function) throws -> UserDefaults {
        let suite = "uploads-tests-" + name
        UserDefaults.standard.removePersistentDomain(forName: suite)
        addTeardownBlock { UserDefaults.standard.removePersistentDomain(forName: suite) }
        return try XCTUnwrap(UserDefaults(suiteName: suite))
    }

    private func until(_ line: UInt = #line, _ isSo: () -> Bool) async {
        for _ in 0..<200 where !isSo() { try? await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    // ------------------------------------------------------------ sending

    func testAScanIsKeptUntilTheNASHasIt() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        var says = Self.there
        says["/api/fs/upload"] = (507, #"{"detail": "The disk is full"}"#)
        let session = Session(signedInTo: nas(says)), taken = try pdf()
        uploads.send(scan: taken, to: "Documents", with: session)
        XCTAssertFalse(isThere(taken), "It has gone to where scans are kept")
        await until { !uploads.busy }
        let scan = try XCTUnwrap(uploads.failed.first?.job.scan)
        XCTAssertEqual(uploads.summary, "Couldn't send Scan 2026-12-23 14.05.pdf: The disk is full")
        XCTAssertTrue(isThere(scans.file(scan)))

        Scripted.says.value = Self.there
        uploads.tryAgain(with: session)
        await until { !uploads.busy }
        XCTAssertNil(uploads.summary)
        XCTAssertEqual(uploads.landed["Documents"], 1)
        XCTAssertFalse(isThere(scans.file(scan)))
    }

    func testWhatIsSentWaitsForTheNAS() async throws {
        let uploads = Uploads(scans: Scans(root: try folder())), session = Session(signedInTo: nas([:]))
        uploads.send(files: [try pdf("a.pdf")], to: "Documents", with: session)
        await until { uploads.waits }
        XCTAssertEqual(uploads.summary, "1 file will be sent when your Nasby answers again. Keep the app open until then.")
        XCTAssertTrue(uploads.failed.isEmpty)

        Scripted.says.value = Self.there
        let isBack = await session.isBack()
        XCTAssertTrue(isBack)
        await until { !uploads.busy }
        XCTAssertNil(uploads.summary)
        XCTAssertEqual(uploads.landed["Documents"], 1)
    }

    func testStoppingToWaitListsWhatIsLeft() async throws {
        let uploads = Uploads(scans: Scans(root: try folder())), session = Session(signedInTo: nas([:]))
        uploads.send(files: [try pdf("a.pdf"), try pdf("b.pdf")], to: "Documents", with: session)
        await until { uploads.waits }
        uploads.stopWaiting()
        XCTAssertFalse(uploads.busy)
        XCTAssertEqual(uploads.summary, "Couldn't send a.pdf and b.pdf: Your Nasby isn't answering.")
        uploads.dismissFailures()
        XCTAssertNil(uploads.summary)
    }

    /// The app was closed after the NAS had all of it and before it could say so.
    func testAScanThatArrivedIsNotSentTwice() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        let scan = Scans.Scan(name: "Scan.pdf", folder: "Documents", who: "nas owner")
        try scans.keep(try pdf(), as: scan)
        uploads.belong(to: "nas owner", by: "abc", with: Session(signedInTo: nas(Self.thereWithScan("scan"))))
        await until { !uploads.busy }
        XCTAssertFalse(isThere(scans.file(scan)))
        XCTAssertFalse(Scripted.asked.value.contains("/api/fs/upload"))
    }

    /// What's there has the scan's name and size, and isn't the scan: that would be gone for good.
    func testAScanIsSentThoughAnotherFileLooksLikeIt() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        try scans.keep(try pdf(), as: .init(name: "Scan.pdf", folder: "Documents", who: "nas owner"))
        uploads.belong(to: "nas owner", by: "abc", with: Session(signedInTo: nas(Self.thereWithScan("else"))))
        await until { !uploads.busy }
        XCTAssertNil(uploads.summary)
        XCTAssertTrue(Scripted.asked.value.contains("/api/fs/upload"))
    }

    func testAScanThatDidNotArriveWholeIsKept() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        var says = Self.there
        says["/api/fs/upload"] = (200, #"{"path": "Documents/Scan.pdf", "bytes": 3}"#)
        uploads.send(scan: try pdf("Scan.pdf"), to: "Documents", with: Session(signedInTo: nas(says)))
        await until { !uploads.busy }
        XCTAssertEqual(uploads.summary, "Couldn't send Scan.pdf: It didn't arrive whole.")
        XCTAssertTrue(isThere(scans.file(try XCTUnwrap(uploads.failed.first?.job.scan))))
    }

    /// Two homes can each have a NAS at one address. A scan that the app has taken along from one to the other is only sent
    /// once somebody has said that it goes there.
    func testAScanThatMayBeForAnotherNASIsntSentUnasked() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans, defaults: try emptyDefaults()) { "theirs owner" }
        let session = Session(signedInTo: nas(Self.there)), why = " It may be for another Nasby that was at this address before. “Try again” sends it to this one."
        try scans.keep(try pdf(), as: .init(name: "Scan.pdf", folder: "Documents", who: "mine owner"))
        scans.handOn(from: "mine", to: "theirs")
        func isAsked(_ line: UInt = #line) async {
            uploads.belong(to: "theirs owner", by: "abc", with: session)
            await until(line) { !uploads.busy }
            XCTAssertFalse(Scripted.asked.value.contains("/api/fs/upload"), line: line)
            XCTAssertEqual(uploads.summary, "Scan.pdf hasn't been sent." + why, line: line)
            XCTAssertEqual(uploads.unsentScans, 1, line: line)
        }
        await isAsked()
        uploads.dismissFailures()
        await isAsked()         // It's kept, and the app was opened again

        uploads.tryAgain(with: session)
        await until { !uploads.busy }
        XCTAssertNil(uploads.summary)
        XCTAssertEqual(uploads.landed["Documents"], 1)
        XCTAssertTrue(scans.all(of: "theirs owner", signIn: nil).isEmpty)
    }

    /// Deleted between the picking and its turn: that's no reason to wait for the NAS.
    func testAPickedFileThatHasGone() async throws {
        let uploads = Uploads(scans: Scans(root: try folder())), session = Session(signedInTo: nas(Self.there)), file = try pdf("a.pdf")
        try FileManager.default.removeItem(at: file)
        uploads.send(files: [file], to: "Documents", with: session)
        await until { !uploads.busy }
        XCTAssertEqual(uploads.failed.map(\.job.name), ["a.pdf"])
        XCTAssertFalse(session.away)
        XCTAssertFalse(Scripted.asked.value.contains("/api/fs/upload"))
    }

    func testScansAreForWhoeverMadeThem() throws {
        let scans = Scans(root: try folder())
        let mine = Scans.Scan(name: "Scan.pdf", who: "nas owner"), theirs = Scans.Scan(name: "Scan.pdf", who: "nas account Sam")
        // Made before the NAS had said who was signed in
        let unsaid = Scans.Scan(name: "Scan.pdf", signIn: "mark", made: .now.addingTimeInterval(5))
        for scan in [mine, theirs, unsaid] { try scans.keep(try pdf(), as: scan) }
        XCTAssertEqual(scans.all(of: "nas owner", signIn: "another").map(\.id), [mine.id])
        XCTAssertEqual(scans.all(of: "nas owner", signIn: "mark").map(\.id), [mine.id, unsaid.id])
        // Once it's known whose it is, it stays theirs with any sign-in
        XCTAssertEqual(scans.all(of: "nas owner", signIn: nil).map(\.id), [mine.id, unsaid.id])
        XCTAssertEqual(scans.all(of: "nas account Sam", signIn: "theirs").map(\.id), [theirs.id])
        // The owner has given the account another name: its sign-in is still the same
        XCTAssertEqual(scans.all(of: "nas account Samuel", signIn: "theirs").map(\.id), [theirs.id])
        XCTAssertEqual(scans.all(of: "nas account Sam", signIn: "another").map(\.id), [])
    }

    func testTwoScansInOneMinute() throws {
        let page = UIGraphicsImageRenderer(size: CGSize(width: 20, height: 30)).image { _ in }, now = Date.now
        let one = try DocumentScanner.Coordinator.pdf(of: 1, at: now) { _ in page }
        let two = try DocumentScanner.Coordinator.pdf(of: 3, at: now) { _ in page }
        XCTAssertEqual(one.lastPathComponent, two.lastPathComponent)
        XCTAssertEqual(CGPDFDocument(one as CFURL)?.numberOfPages, 1)
        XCTAssertEqual(CGPDFDocument(two as CFURL)?.numberOfPages, 3)
    }

    func testUploadsWords() {
        let many = 1204.formatted()
        XCTAssertEqual(Uploads.sending(1, of: 1, isKept: true), "Sending 1 file…")
        XCTAssertEqual(Uploads.sending(1205, of: 1204, isKept: false), "Sending \(many) of \(many)… Keep the app open.")
        XCTAssertEqual(Uploads.waiting(1204, isKept: true), "\(many) files will be sent when your Nasby answers again.")
        XCTAssertEqual(Uploads.waiting(1, isKept: false), "1 file will be sent when your Nasby answers again. Keep the app open until then.")
        XCTAssertEqual(Uploads.unsent(["a.pdf", "a photo"], "No."), "Couldn't send a.pdf and a photo: No.")
        XCTAssertEqual(Uploads.unsent(["a photo", "a photo"], "No."), "Couldn't send 2 files: No.")
        XCTAssertEqual(Uploads.unsent(["a", "b", "c", "d"], "No."), "Couldn't send 4 files: No.")
        XCTAssertEqual(Uploads.unsure(["a", "b"]), "a and b haven't been sent. They may be for another Nasby that was at this address before. “Try again” sends them to this one.")
    }

    /// What was picked is nowhere in the app: closed in the middle, it said nothing of what was left.
    func testWhatWasPickedIsNamedAfterTheAppWasClosed() async throws {
        let defaults = try emptyDefaults(), scans = Scans(root: try folder())
        func opened(by who: String = "nas owner") -> Uploads {
            let uploads = Uploads(scans: scans, defaults: defaults) { who }
            addTeardownBlock { @MainActor in uploads.stop() }
            uploads.belong(to: who, by: who, with: Session(signedInTo: nas([:])))
            return uploads
        }
        let first = opened()
        XCTAssertTrue(first.lost.isEmpty)
        // The NAS takes the first, and is gone by the second
        Scripted.once.value = ["/api/fs/upload"]
        first.send(files: [try pdf("a.pdf"), try pdf("b.pdf"), try pdf("c.pdf")], to: "Documents", with: Session(signedInTo: nas(Self.there)))
        await until { first.waits }
        XCTAssertEqual(first.done, 1)
        first.send(scan: try pdf(), to: "Documents", with: Session(signedInTo: nas([:])))

        // iOS has closed it, and somebody opens it
        XCTAssertTrue(opened(by: "nas account Sam").lost.isEmpty, "nobody else's business")
        let next = opened(), words = "The app didn't finish sending b.pdf and c.pdf. If they aren't on your NAS, upload them again."
        XCTAssertEqual(next.lost.map(\.words), [words])
        XCTAssertEqual(next.staying(of: "nas owner", by: "nas owner"), "A scan that isn't on the NAS yet stays on this \(ThisDevice.name) until you sign in again. " + words)
        XCTAssertFalse(opened().lost.isEmpty, "nobody has seen it yet")
        next.sawLost()
        XCTAssertTrue(next.lost.isEmpty)
        XCTAssertTrue(opened().lost.isEmpty, "it's said once")
    }

    /// The session ended in the middle, and somebody else was signed in before they came back. The app was open all along.
    func testWhatWasPickedIsNamedAfterSomebodyElseWasSignedIn() async throws {
        var who = "nas owner"
        let uploads = Uploads(scans: Scans(root: try folder()), defaults: try emptyDefaults()) { who }
        func signIn(_ account: String) {
            who = account
            uploads.belong(to: account, by: account, with: Session(signedInTo: nas([:])))
        }
        signIn("nas owner")
        uploads.send(files: [try pdf("Lease.pdf")], to: "Documents", with: Session(signedInTo: nas([:])))
        await until { uploads.waits }
        uploads.stop()
        signIn("nas account Sam")
        XCTAssertTrue(uploads.lost.isEmpty, "nobody else's business")
        uploads.stop()
        signIn("nas owner")
        XCTAssertEqual(uploads.lost.map(\.words), ["The app didn't finish sending Lease.pdf. If it isn't on your NAS, upload it again."])
        uploads.stop()
    }

    /// They upload something else before they've seen what was left the last time, and the app is closed again.
    func testWhatWasLeftBeforeIsNamedAsWell() async throws {
        let defaults = try emptyDefaults(), scans = Scans(root: try folder()), me = "nas owner"
        func opened() -> Uploads {
            let uploads = Uploads(scans: scans, defaults: defaults) { me }
            addTeardownBlock { @MainActor in uploads.stop() }
            uploads.belong(to: me, by: "abc", with: Session(signedInTo: nas([:])))
            return uploads
        }
        func upload(_ name: String, with uploads: Uploads) async throws {
            uploads.send(files: [try pdf(name)], to: "Documents", with: Session(signedInTo: nas([:])))
            await until { uploads.waits }
        }
        func left(_ name: String) -> String { "The app didn't finish sending \(name). If it isn't on your NAS, upload it again." }
        try await upload("a.pdf", with: opened())
        let second = opened()
        try await upload("b.pdf", with: second)
        XCTAssertEqual(second.staying(of: me, by: "abc"), left("a.pdf") + " If you sign out, b.pdf won't be sent.")

        // Whoever reads that something wasn't sent uploads it again: the same twice is said once
        let third = opened(), both = left("a.pdf") + " " + left("b.pdf")
        XCTAssertEqual(third.staying(of: me, by: "abc"), both)
        try await upload("b.pdf", with: third)
        third.stop()
        third.belong(to: me, by: "new", with: Session(signedInTo: nas([:])))
        XCTAssertEqual(third.staying(of: me, by: "new"), both + " If you sign out, b.pdf won't be sent.", "The session ended meanwhile")
        let fourth = opened()
        XCTAssertEqual(fourth.staying(of: me, by: "abc"), both)
        fourth.sawLost()
        XCTAssertNil(opened().staying(of: me, by: "abc"), "All of it was seen")
    }

    /// The owner gives the account another name before the app is opened again. Its sign-in is still the same.
    func testWhatWasPickedIsNamedToAnAccountThatWasRenamed() async throws {
        let defaults = try emptyDefaults(), scans = Scans(root: try folder())
        func said(to who: String, by sign: String) -> String? {
            let uploads = Uploads(scans: scans, defaults: defaults) { who }
            uploads.belong(to: who, by: sign, with: Session(signedInTo: nas([:])))
            return uploads.staying(of: who, by: sign)
        }
        let first = Uploads(scans: scans, defaults: defaults) { "nas account Kim" }
        first.belong(to: "nas account Kim", by: "one", with: Session(signedInTo: nas([:])))
        first.send(files: [try pdf("Lease.pdf")], to: "Documents", with: Session(signedInTo: nas([:])))
        await until { first.waits }
        addTeardownBlock { @MainActor in first.stop() }

        XCTAssertNil(said(to: "nas account Robin", by: "two"), "nobody else's business")
        let words = "The app didn't finish sending Lease.pdf. If it isn't on your NAS, upload it again."
        XCTAssertEqual(said(to: "nas account Kimberly", by: "one"), words)
        XCTAssertEqual(said(to: "nas account Kimberly", by: "three"), words, "It's hers with any sign-in now")
        XCTAssertNil(said(to: "nas account Kim", by: "four"), "Whoever is given the old name has nothing to do with it")
    }

    /// Every tab has a strip of its own with that note, and comes into view again and again.
    func testWhatWasLeftIsReadOutOnce() async throws {
        var who = "nas owner"
        let uploads = Uploads(scans: Scans(root: try folder()), defaults: try emptyDefaults()) { who }
        func signIn(_ account: String) {
            who = account
            uploads.belong(to: account, by: account, with: Session(signedInTo: nas([:])))
        }
        func leaveBehind(_ name: String) async throws {
            uploads.send(files: [try pdf(name)], to: "Documents", with: Session(signedInTo: nas([:])))
            await until { uploads.waits }
            uploads.stop()
            signIn("nas account Sam")
            XCTAssertFalse(uploads.sayLost(), "There's nothing to say")
            uploads.stop()
            signIn("nas owner")
        }
        signIn("nas owner")
        try await leaveBehind("a.pdf")
        XCTAssertEqual([uploads.sayLost(), uploads.sayLost()], [true, false], "Once, by the tab that's open")
        signIn("nas owner")
        XCTAssertFalse(uploads.sayLost(), "The app was only come back to")
        uploads.stop()
        signIn("nas owner")
        XCTAssertFalse(uploads.sayLost(), "It's still the same note")
        uploads.sawLost()
        XCTAssertFalse(uploads.sayLost())
        try await leaveBehind("b.pdf")
        XCTAssertTrue(uploads.sayLost(), "That's another note")
        uploads.stop()
    }

    /// The session has ended. They go to type another address, where nobody is signed in, and come back to the same one.
    func testWhatWasPickedGoesOnAfterALookAtTheAddressPage() async throws {
        var who: String? = "nas owner"
        let uploads = Uploads(scans: Scans(root: try folder()), defaults: try emptyDefaults()) { who }
        uploads.belong(to: "nas owner", by: "one", with: Session(signedInTo: nas([:])))
        uploads.send(files: [try pdf("Lease.pdf")], to: "Documents", with: Session(signedInTo: nas([:])))
        await until { uploads.waits }
        uploads.stop()
        who = nil
        uploads.stop()
        who = "nas owner"
        uploads.belong(to: "nas owner", by: "two", with: Session(signedInTo: nas([:])))
        XCTAssertTrue(uploads.busy)
        XCTAssertEqual(uploads.staying(of: who, by: "two"), "If you sign out, Lease.pdf won't be sent.")
        uploads.stop()
    }

    func testWhatHasArrivedOrWasSeenIsntNamed() async throws {
        let defaults = try emptyDefaults(), scans = Scans(root: try folder())
        func opened() -> Uploads { Uploads(scans: scans, defaults: defaults) { "nas owner" } }
        func left() -> Uploads.Picked? {
            let next = opened()
            next.belong(to: "nas owner", by: "abc", with: Session(signedInTo: nas([:])))
            return next.lost.first
        }
        let uploads = opened()
        uploads.send(files: [try pdf("a.pdf"), try pdf("b.pdf")], to: "Documents", with: Session(signedInTo: nas(Self.there)))
        await until { !uploads.busy }
        XCTAssertNil(left())

        // It says itself what couldn't be sent, as long as it's open
        uploads.send(files: [try pdf("c.pdf")], to: "Documents", with: Session(signedInTo: nas([:])))
        await until { uploads.waits }
        uploads.stopWaiting()
        XCTAssertEqual(left()?.names, ["c.pdf"])
        uploads.dismissFailures()
        XCTAssertNil(left())

        // The session ended: it goes on when they're back, or is named if the app is closed before that
        uploads.belong(to: "nas owner", by: "abc", with: Session(signedInTo: nas([:])))
        uploads.send(files: [try pdf("d.pdf")], to: "Documents", with: Session(signedInTo: nas([:])))
        await until { uploads.waits }
        XCTAssertEqual(uploads.staying(of: "nas owner", by: "abc"), "If you sign out, d.pdf won't be sent.")
        uploads.stop()
        XCTAssertEqual(left()?.names, ["d.pdf"])
        uploads.forget("nas owner")
        XCTAssertNil(left(), "signed out, and told so before")
        XCTAssertNil(uploads.staying(of: "nas owner", by: "abc"))
    }

    /// A lock in the middle cuts off what was picked. A scan is kept, and goes on another time.
    func testTheIPhoneStaysAwakeWhileWhatWasPickedIsSent() async throws {
        let uploads = Uploads(scans: Scans(root: try folder()), defaults: try emptyDefaults())
        var isAwake: Bool { Awake.reasons.contains("uploads") }
        uploads.send(files: [try pdf("a.pdf")], to: "Documents", with: Session(signedInTo: nas(Self.there)))
        XCTAssertTrue(isAwake)
        XCTAssertEqual(uploads.summary, "Sending 1 file… Keep the app open.")
        await until { !uploads.busy }
        XCTAssertFalse(isAwake)

        uploads.send(files: [try pdf("b.pdf")], to: "Documents", with: Session(signedInTo: nas([:])))
        XCTAssertTrue(isAwake)
        await until { uploads.waits }
        XCTAssertFalse(isAwake, "it may take the NAS all night to come back")
        uploads.stop()
        XCTAssertFalse(isAwake)

        uploads.send(scan: try pdf(), to: "Documents", with: Session(signedInTo: nas(Self.there)))
        XCTAssertFalse(isAwake)
        XCTAssertEqual(uploads.summary, "Sending 1 file…")
        await until { !uploads.busy }
    }

    func testWhatIsSaidOfWhatWasPicked() {
        func files(_ names: String...) -> Uploads.Picked {
            Uploads.Picked(in: names.map { Uploads.Job(source: .file(URL(fileURLWithPath: "/" + $0)), name: $0) })
        }
        // Their names are known as they're fetched
        func photos(_ count: Int, _ names: String...) -> Uploads.Picked {
            Uploads.Picked(in: (0..<count).map {
                Uploads.Job(source: .photo(PhotosPickerItem(itemIdentifier: "\($0)")), name: $0 < names.count ? names[$0] : Uploads.Job.unnamed)
            })
        }
        let and = { (names: String...) in names.formatted(.list(type: .and)) }
        let start = "The app didn't finish sending ", one = " If it isn't on your NAS, upload it again.", more = " If they aren't on your NAS, upload them again."
        XCTAssertEqual(files("Lease.pdf").words, start + "Lease.pdf." + one)
        XCTAssertEqual(photos(1).words, start + "a photo." + one)
        XCTAssertEqual(photos(1204).words, start + "\(1204.formatted()) photos." + more)
        XCTAssertEqual(photos(2, "IMG_1.HEIC").words, start + "\(and("IMG_1.HEIC", "1 more"))." + more)
        XCTAssertEqual(photos(50, "IMG_1.HEIC").words, start + "50 photos (\(and("IMG_1.HEIC", "49 more")))." + more)
        XCTAssertEqual(files("a", "b", "c").words, start + "\(and("a", "b", "c"))." + more)
        XCTAssertEqual(files("a", "b", "c", "d", "e").words, start + "5 files (\(and("a", "b", "c", "2 more")))." + more)
        XCTAssertEqual(files("a", "b").parting, "If you sign out, \(and("a", "b")) won't be sent.")
        XCTAssertEqual(photos(47).parting, "If you sign out, 47 photos won't be sent.")
    }

    /// A Live Photo is offered as a folder too, with its picture and its motion in it, and a folder can't be sent.
    func testALivePhotoIsSentAsItsPicture() async throws {
        let place = try folder(), live = place.appendingPathComponent("IMG_1.pvt", isDirectory: true)
        try FileManager.default.createDirectory(at: live, withIntermediateDirectories: true)
        func taken(from offered: [(type: String, file: String)]) async throws -> String {
            let photo = NSItemProvider()
            for (type, file) in offered {
                let url = place.appendingPathComponent(file)
                if url != live { try Data("one".utf8).write(to: url) }
                photo.registerFileRepresentation(forTypeIdentifier: type, fileOptions: [], visibility: .all) { done in
                    done(url, false, nil)
                    return nil
                }
            }
            let picked = try await withCheckedThrowingContinuation { back in
                _ = photo.loadTransferable(type: PickedFile.self) { back.resume(with: $0) }
            }
            try FileManager.default.removeItem(at: picked.url.deletingLastPathComponent())
            return picked.url.lastPathComponent
        }
        let bundle = (type: "com.apple.live-photo-bundle", file: "IMG_1.pvt"), heic = (type: "public.heic", file: "IMG_1.HEIC")
        let taken = try await [taken(from: [bundle, heic]), taken(from: [heic, (type: "public.jpeg", file: "IMG_1.JPG")]),
                               taken(from: [(type: "com.apple.quicktime-movie", file: "IMG_2.MOV")])]
        XCTAssertEqual(taken, ["IMG_1.HEIC", "IMG_1.HEIC", "IMG_2.MOV"], "The picture, as it's offered first")
    }

    /// While iOS's own copy of one picture is still there, it adds a long code to the name of the next that's called the same.
    func testPhotosWithTheSameNameKeepIt() async throws {
        let photo = try folder().appendingPathComponent("IMG_1.HEIC")
        try Data("one".utf8).write(to: photo)
        let names = try await withThrowingTaskGroup(of: String.self) { all in
            for _ in 0..<12 {
                all.addTask {
                    let offered = NSItemProvider()
                    offered.registerFileRepresentation(forTypeIdentifier: "public.heic", fileOptions: [], visibility: .all) { done in
                        done(photo, false, nil)
                        return nil
                    }
                    let picked = try await withCheckedThrowingContinuation { back in
                        _ = offered.loadTransferable(type: PickedFile.self) { back.resume(with: $0) }
                    }
                    try FileManager.default.removeItem(at: picked.url.deletingLastPathComponent())
                    return picked.url.lastPathComponent
                }
            }
            var names: [String] = []
            for try await name in all { names.append(name) }
            return names
        }
        XCTAssertEqual(names, Array(repeating: "IMG_1.HEIC", count: 12))
    }

    func testOnlyTheCodeFromIOSLeavesAName() {
        let code = "-E2C81C4D-1859-40F6-8667-A28FDC1EBDD0"
        XCTAssertEqual(PickedFile.name("IMG_1\(code).HEIC"), "IMG_1.HEIC")
        XCTAssertEqual(PickedFile.name("Trip to Rome 2.5\(code).MOV"), "Trip to Rome 2.5.MOV")
        XCTAssertEqual(PickedFile.name("Lease\(code)"), "Lease")
        // Some pictures are called nothing but such a code
        for own in [code.dropFirst() + ".HEIC", code + ".HEIC", "IMG_1.HEIC", "IMG-20261228-WA0001.jpg", "IMG_1\(code) edited.HEIC"].map({ String($0) }) {
            XCTAssertEqual(PickedFile.name(own), own)
        }
        XCTAssertEqual(PickedFile.name("\(code.dropFirst())\(code).HEIC"), "\(code.dropFirst()).HEIC")
    }

    // ------------------------------------------------------------ folders in the Files app

    func testARenamedFolderStaysTheSameToFiles() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        XCTAssertEqual(marks.mark(of: "Bills/untitled folder/2026"), "Bills/untitled folder/2026")
        XCTAssertEqual(marks.mark(of: ""), "")
        marks.moved("Bills/untitled folder", to: "Bills/Water")
        XCTAssertEqual(marks.path(of: "Bills/untitled folder/2026"), "Bills/Water/2026")
        XCTAssertEqual(marks.mark(of: "Bills/Water/2026"), "Bills/untitled folder/2026")
        XCTAssertEqual(marks.mark(of: "Bills/Waterworks"), "Bills/Waterworks")
        XCTAssertEqual(marks.path(of: "Bills/untitled folders"), "Bills/untitled folders")
        XCTAssertEqual(marks.path(of: ""), "")

        // The next one has the name that one had
        let next = marks.mark(of: "Bills/untitled folder")
        XCTAssertNotEqual(next, "Bills/untitled folder")
        XCTAssertEqual(marks.mark(of: "Bills/untitled folder"), next)
        XCTAssertEqual(marks.mark(of: "Bills/untitled folder/a/b"), next + "/a/b")
        XCTAssertEqual(marks.path(of: next + "/a/b"), "Bills/untitled folder/a/b")
        marks.moved(next, to: "Bills/Power")
        XCTAssertEqual(marks.path(of: next), "Bills/Power")
        XCTAssertEqual(marks.path(of: "Bills/untitled folder"), "Bills/Water")

        // One inside it, and then a new one there with that one's old name
        marks.moved("Bills/untitled folder/2026", to: "Bills/Water/Last year")
        marks.moved("Bills/untitled folder", to: "Bills/City water")
        XCTAssertEqual(marks.path(of: "Bills/untitled folder/2026/May"), "Bills/City water/Last year/May")
        let new = marks.mark(of: "Bills/City water/2026")
        XCTAssertNotEqual(new, "Bills/untitled folder/2026")
        XCTAssertEqual(marks.path(of: new), "Bills/City water/2026")

        // Gone: nothing is said of it or of what was in it any more
        marks.forget("Bills/untitled folder")
        XCTAssertEqual(marks.path(of: "Bills/untitled folder/2026"), "Bills/untitled folder/2026")
        XCTAssertEqual(marks.mark(of: "Bills/City water/2026"), "Bills/City water/2026")
        XCTAssertEqual(marks.path(of: next), "Bills/Power")
    }

    func testTwoFoldersWhoseNamesReadTheSame() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        let one = "Docs/Mu\u{308}ller", other = "Docs/M\u{fc}ller"
        // Renamed from the one to the other
        marks.moved(one, to: other)
        XCTAssertEqual(marks.path(of: one).map { Array($0.utf8) }, Array(other.utf8))
        XCTAssertEqual(Array(marks.mark(of: other).utf8), Array(one.utf8))
        marks.moved(one, to: "Docs/Paul")
        XCTAssertEqual(marks.path(of: one).map { Array($0.utf8) }, Array("Docs/Paul".utf8))
        XCTAssertEqual(marks.path(of: other).map { Array($0.utf8) }, Array(other.utf8))
        XCTAssertEqual(Array(marks.mark(of: other).utf8), Array(other.utf8))
    }

    /// What's to be done to a folder that isn't where it was is done where it is by now, but never to another one that
    /// has got the first name of one that's gone.
    func testWhereAFolderIsByNow() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        XCTAssertNil(marks.path(of: "2025/May", after: "2025/May"))
        marks.moved("2025", to: "2025 old")
        XCTAssertEqual(marks.path(of: "2025/May", after: "2025/May"), "2025 old/May")
        XCTAssertNil(marks.path(of: "2025/May", after: "2025 old/May"))
        marks.moved("2025/May", to: "2025 old/Spring")
        XCTAssertEqual(marks.path(of: "2025/May", after: "2025 old/May"), "2025 old/Spring")
        marks.forget("2025/May")
        XCTAssertNil(marks.path(of: "2025/May", after: "2025 old/Spring"))
        marks.moved("2025", to: "2025")
        XCTAssertEqual(marks.path(of: "2025/June", after: "2025 old/June"), "2025/June")
        marks.moved("2025", to: "2024")
        marks.forget("2025")
        XCTAssertNil(marks.path(of: "2025", after: "2024"))
    }

    /// A folder is deleted in Files, and another put in its place. iOS can ask for the first to be deleted once more.
    func testAFolderMadeWhereOneWas() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        marks.moved("Docs/untitled folder", to: "Docs/A")
        for old in ["Docs/untitled folder", "Docs/B"] {
            let path = try XCTUnwrap(marks.path(of: old))
            marks.made(path)
            let new = marks.mark(of: path)
            XCTAssertNotEqual(new, old)
            XCTAssertNotEqual(marks.path(of: old), path)
            XCTAssertNotEqual(marks.path(of: old + "/c"), path + "/c")
            marks.forget(old)
            XCTAssertEqual(marks.path(of: new), path)
            XCTAssertEqual(marks.path(of: new + "/c"), path + "/c")
        }
    }

    /// Folders made, renamed and deleted as it comes: each keeps the mark it got first, and no two have the same.
    /// Some go on the web, and Files hears of it later. The mark of one that's gone never stands for another.
    func testFoldersKeepTheirMarksWhateverHappens() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        var seed: UInt64 = 7
        func roll(_ n: Int) -> Int {
            seed = seed &* 6364136223846793005 &+ 1442695040888963407
            return Int(seed >> 33) % n
        }
        var folders: [(path: String, mark: String)] = []           // as the NAS has them, and as Files knows them
        var gone: Set<String> = []                                 // the marks of those that Files still has
        for step in 0..<1200 {
            let names = ["a", "b", "c", "untitled folder"], above = folders.isEmpty || roll(3) == 0 ? "" : folders[roll(folders.count)].path + "/"
            switch roll(7) {
            case 0, 1, 2:
                let path = above + names[roll(names.count)]
                guard above.split(separator: "/").count < 4, !folders.contains(where: { $0.path == path }) else { continue }
                // Made in Files, or on the web, where nobody notices that it's another one
                if gone.contains(marks.mark(of: path)), roll(2) == 0 { marks.made(path) }
                folders.append((path, marks.mark(of: path)))
                gone.remove(marks.mark(of: path))
            case 3, 4:
                guard !folders.isEmpty else { continue }
                let it = folders[roll(folders.count)], up = (it.path as NSString).deletingLastPathComponent
                let path = (up.isEmpty ? "" : up + "/") + names[roll(names.count)]
                guard !folders.contains(where: { $0.path == path }) else { continue }
                marks.moved(it.mark, to: path)
                for i in folders.indices where folders[i].path == it.path || folders[i].path.hasPrefix(it.path + "/") {
                    folders[i].path = path + folders[i].path.dropFirst(it.path.count)
                }
            case 5:
                guard !folders.isEmpty, roll(3) == 0 else { continue }
                let it = folders[roll(folders.count)], those = folders.filter { $0.path == it.path || $0.path.hasPrefix(it.path + "/") }
                folders.removeAll { $0.path == it.path || $0.path.hasPrefix(it.path + "/") }
                if roll(2) == 0 { marks.forget(it.mark) } else { gone.formUnion(those.map(\.mark)) }
            default:
                guard !gone.isEmpty else { continue }
                let one = gone.sorted()[roll(gone.count)]
                marks.forget(one)
                gone = gone.filter { $0 != one && !$0.hasPrefix(one + "/") }
            }
            XCTAssertEqual(Set(folders.map(\.mark)).count, folders.count, "step \(step)")
            XCTAssertTrue(gone.isDisjoint(with: folders.map(\.mark)), "step \(step)")
            for one in folders {
                XCTAssertEqual(marks.path(of: one.mark), one.path, "step \(step)")
                XCTAssertEqual(marks.mark(of: one.path), one.mark, "step \(step)")
            }
            for one in gone {
                guard let path = marks.path(of: one) else { continue }
                XCTAssertFalse(folders.contains { $0.path == path }, "\(one) stands for \(path), step \(step)")
            }
        }
        XCTAssertGreaterThan(folders.count, 5)
    }

    func testWhatWasSentIsFoundInARenamedFolder() throws {
        let sent = FilesSent(shelf: try folder()), at = Date(timeIntervalSince1970: 1_790_000_000)
        sent.keep(.init(path: "Bills/untitled folder/may.pdf", size: 5, changed: at), for: "one")
        sent.keep(.init(path: "Bills/untitled folders/may.pdf", size: 5, changed: at), for: "two")
        sent.moved("Bills/untitled folder", to: "Bills/Water")
        XCTAssertEqual(sent.note(for: "one", size: 5, changed: at)?.path, "Bills/Water/may.pdf")
        XCTAssertEqual(sent.note(for: "two", size: 5, changed: at)?.path, "Bills/untitled folders/may.pdf")
    }

    /// What's asked while a folder gets another name is asked again, and one waits for the other.
    func testAskingWhileAFolderIsRenamed() async throws {
        let turns = Turns(), asked = Locked(0), order = Locked<[String]>([])
        async let found = turns.between {
            asked.value += 1
            if asked.value == 1 {
                try await Task.sleep(for: .milliseconds(200))
                throw APIError.notFound("")
            }
            return asked.value
        }
        try await Task.sleep(for: .milliseconds(50))
        async let first: Void = turns.alone {
            order.value.append("in")
            try await Task.sleep(for: .milliseconds(300))
            order.value.append("out")
        }
        try await Task.sleep(for: .milliseconds(20))
        async let second: Void = turns.alone { order.value.append("next") }
        let (number, _, _) = try await (found, first, second)
        XCTAssertGreaterThan(number, 1)
        XCTAssertEqual(order.value, ["in", "out", "next"])
        do {
            _ = try await turns.between { () async throws -> Int in throw APIError.notFound("") }
            XCTFail("Nothing happened meanwhile, so it's gone")
        } catch APIError.notFound {}
    }

    // ------------------------------------------------------------ whether it's a Nasby that answers

    func testKnockingRemembersAYesForAWhile() async throws {
        let client = nas(Self.there)
        try await client.knock()
        try await client.knock()
        XCTAssertEqual(Scripted.asked.value, ["/api/health"])
        Scripted.says.value = [:]
        try await client.knock()
        do {
            try await client.knock(again: true)
            XCTFail("It isn't there")
        } catch {}
        do {
            try await client.knock()
            XCTFail("The yes from before doesn't count any more")
        } catch {}
    }

    func testKnockingAtSomebodyElses() async {
        let client = nas(["/api/health": (200, "<html>Sign in to the hotel's Wi-Fi</html>")])
        do {
            try await client.knock()
            XCTFail("That isn't a Nasby")
        } catch {
            XCTAssertEqual(error as? APIError, .notNasby)
        }
    }

    func testWhatIsRefused() {
        XCTAssertTrue(APIError.notAllowed("").isRefusal)
        XCTAssertTrue(APIError.server(status: 400, message: "").isRefusal)
        XCTAssertFalse(APIError.server(status: 408, message: "").isRefusal)
        XCTAssertFalse(APIError.server(status: 503, message: "").isRefusal)
        XCTAssertFalse(APIError.unreachable("").isRefusal)
        XCTAssertFalse(APIError.notSignedIn.isRefusal)
    }

    // ------------------------------------------------------------ what Files has been shown

    func testWhatFilesWasShownOfAFolder() throws {
        let seen = FilesSeen(shelf: try folder()), end = String(repeating: "/a folder with a long name", count: 10)
        seen.remember(["f/1", "d/x"], in: "2024" + end)
        seen.remember(["f/2"], in: "2025" + end)
        XCTAssertEqual(seen.ids(in: "2024" + end), ["f/1", "d/x"])
        XCTAssertEqual(seen.ids(in: "2025" + end), ["f/2"])
        XCTAssertEqual(seen.ids(in: "2026" + end), [])
        XCTAssertEqual(Set(seen.folders()), ["2024" + end, "2025" + end])
        seen.forget(["2024" + end])
        XCTAssertEqual(seen.folders(), ["2025" + end])
    }

    /// Earlier versions named a folder's file by the end of its path.
    func testWhatAnEarlierVersionWroteDown() throws {
        let shelf = try folder(), seen = FilesSeen(shelf: shelf)
        try Data("Documents\nf/1\nf/2".utf8).write(to: shelf.appendingPathComponent("RG9jdW1lbnRz"))
        XCTAssertEqual(seen.folders(), ["Documents"])
        XCTAssertEqual(seen.ids(in: "Documents"), ["f/1", "f/2"])
    }

    func testAFolderMadeInFilesIsLookedAt() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json")), seen = FilesSeen(shelf: try folder())
        seen.remember(["f/1"], in: "Bills", stamp: "abc")
        XCTAssertEqual(seen.stamp(of: "Bills"), "abc")
        XCTAssertEqual(seen.ids(in: "Bills"), ["f/1"])
        seen.start("Bills")
        XCTAssertEqual(seen.ids(in: "Bills"), ["f/1"], "It was known already")
        seen.start("Bills/New")
        XCTAssertNil(seen.stamp(of: "Bills/New"))
        seen.start("Bills/New/Inside")
        seen.start("Bills/Newer")
        XCTAssertEqual(Set(seen.folders()), ["Bills", "Bills/New", "Bills/New/Inside", "Bills/Newer"])
        // What's added to a folder leaves the rest of what's known of it as it is
        seen.remember(["f/1"], beyond: ["f/7"], in: "Bills", stamp: "abc")
        seen.add("f/8", in: "Bills")
        XCTAssertEqual(seen.ids(in: "Bills"), ["f/1", "f/7", "f/8"])
        XCTAssertEqual(seen.beyond(in: "Bills"), ["f/7"])
        XCTAssertEqual(seen.stamp(of: "Bills"), "abc")
        // Known by its first name, wherever it is by now
        marks.moved("Bills/New", to: "Bills/Old")
        seen.forget(["Bills/New"], marks)
        XCTAssertEqual(Set(seen.folders()), ["Bills", "Bills/Newer"])
    }

    func testWhatIOSAsksAbout() {
        let open = FoldersOpen(), now = Date.now
        XCTAssertNil(open.take(), "All of them")
        open.hasChanged("Bills", at: now)
        open.hasChanged("Books", at: now)
        XCTAssertEqual(open.take(at: now.addingTimeInterval(1)), ["Bills", "Books"])
        XCTAssertNil(open.take(at: now.addingTimeInterval(2)), "It has been told about those")
        open.hasChanged("Bills", at: now)
        XCTAssertNil(open.take(at: now.addingTimeInterval(60)), "Too long ago")
    }

    func testFilesStillBeingAddedAreLeftOut() throws {
        let sent = FilesSent(shelf: try folder()), now = Date.now
        sent.keep(.init(path: "Documents/a.pdf", size: 4, changed: nil, at: now), for: "new/1")
        sent.keep(.init(path: "Documents/b.pdf", size: 4, changed: nil, at: now), for: "new/2")
        XCTAssertEqual(sent.waiting(at: now), ["Documents/a.pdf", "Documents/b.pdf"])
        sent.told("new/1")
        XCTAssertEqual(sent.waiting(at: now), ["Documents/b.pdf"])
        XCTAssertNotNil(sent.note(for: "new/1", size: 4, changed: nil), "iOS may ask once more")
        XCTAssertEqual(sent.waiting(at: now.addingTimeInterval(900)), [], "iOS may have given it up")
        // Written down by an earlier version
        let old = try JSONDecoder().decode(FilesSent.Note.self, from: Data(#"{"path": "a", "size": 1, "at": 0}"#.utf8))
        XCTAssertNil(old.isTold)
    }

    // ------------------------------------------------------------ a look round

    private struct Thing: FilesEntry, Equatable {
        var key: String, place: String, looks: String
    }

    /// A NAS that others change too, with a list that's cut short after eight files.
    private struct Drive: Sendable {
        var folders: Set<String> = [""], files: [Int: (folder: String, name: String)] = [:]
        static let most = 8

        func thing(_ n: Int) -> Thing? { files[n].map { Thing(key: "f/\(n)", place: $0.folder, looks: $0.name) } }

        func find(_ key: String) -> Thing? {
            if key.hasPrefix("f/") { return thing(Int(key.dropFirst(2))!) }
            let folder = String(key.dropFirst(2))
            return folders.contains(folder) ? Thing(key: key, place: (folder as NSString).deletingLastPathComponent, looks: folder) : nil
        }

        func list(_ folder: String) -> (items: [Thing], isCut: Bool) {
            let within = folders.filter { !$0.isEmpty && ($0 as NSString).deletingLastPathComponent == folder }.sorted()
            let here = files.filter { $0.value.folder == folder }.sorted { ($0.value.name, $0.key) < ($1.value.name, $1.key) }
            return (within.map { Thing(key: "d/" + $0, place: folder, looks: $0) } + here.prefix(Self.most).compactMap { thing($0.key) }, here.count > Self.most)
        }

        mutating func remove(_ folder: String) {
            folders = folders.filter { $0 != folder && !$0.hasPrefix(folder + "/") }
            files = files.filter { $0.value.folder != folder && !$0.value.folder.hasPrefix(folder + "/") }
        }
    }

    private struct Dice: RandomNumberGenerator {
        var state: UInt64
        mutating func next() -> UInt64 {
            state &+= 0x9E37_79B9_7F4A_7C15
            var z = state
            z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
            z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
            return z ^ (z >> 31)
        }
    }

    /// Whatever happens on the NAS and in Files, in whatever order it's looked at, and though some answers never get
    /// to iOS: it ends up with what's on the NAS, and is never told that a file is gone which is still in a folder
    /// it knows, unless the one it was shown in is gone. It takes nothing away by itself, not even with a folder.
    func testFilesEndsUpWithWhatTheNASHas() async throws {
        for seed in [2, 5, 31] as [UInt64] {
            var dice = Dice(state: seed), number = 0
            let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json")), seen = FilesSeen(shelf: try folder())
            let told = FilesTold(file: try folder().appendingPathComponent("told.json"))
            let drive = Locked(Drive()), trouble = Locked<String?>(nil), sudden = Locked<String?>(nil)
            var phone: [String: Thing] = [:], point = 0

            func tell(_ round: FilesRound<Thing>) {
                for one in round.changed { phone[one.key] = one }
                for key in round.gone {
                    if let n = Int(key.dropFirst(2)), key.hasPrefix("f/"), let there = drive.value.files[n], !round.gone.contains("d/" + (phone[key]?.place ?? "")) {
                        XCTAssertFalse(seen.folders(atMost: .max).contains(there.folder), "\(key) is in \(there.folder), seed \(seed)")
                    }
                    phone[key] = nil
                }
            }
            func look(at some: [String]? = nil) async throws {
                for turn in 0... {
                    let from = Data("\(point)".utf8), some = told.isAskedAgain(from: from, seen) ? nil : some
                    let round = try await FilesRound<Thing>.look(at: some ?? seen.folders(atMost: .max), isAll: some == nil, seen: seen, places: marks, most: 12, asks: 3) { mark in
                        if trouble.value == mark { throw APIError.server(status: 500, message: "") }
                        // On the web, one can go right after it was listed
                        defer { if sudden.value == mark, !mark.isEmpty { drive.value.remove(mark) } }
                        return drive.value.list(mark)
                    } find: { drive.value.find($0) }
                    round.writeDown(in: seen, marks, told, from: from)
                    if Int.random(in: 0..<8, using: &dice) == 0 { continue }          // it never gets there
                    point += 1
                    tell(round)
                    guard round.isMore else { return }
                    XCTAssertLessThan(turn, 200, "It never comes to an end")
                    if turn > 200 { return }
                }
            }
            func open(_ mark: String) {
                let now = drive.value.list(mark)
                for one in now.items { phone[one.key] = one }
                seen.opened(mark, now.items, isCut: now.isCut)
            }

            open("")
            for step in 0..<400 {
                let all = drive.value.folders.sorted(), known = seen.folders(atMost: .max).sorted()
                let file = drive.value.files.keys.sorted().randomElement(using: &dice), any = all.randomElement(using: &dice)!
                switch Int.random(in: 0..<20, using: &dice) {
                case 0...5:
                    number += 1
                    drive.value.files[number] = (any, "n\(Int.random(in: 0..<50, using: &dice))")
                case 6: if let file { drive.value.files[file] = nil }
                case 7: if let file { drive.value.files[file]!.name = "r\(step)" }
                case 8, 9: if let file { drive.value.files[file]!.folder = any }
                case 10, 11: if any.split(separator: "/").count < 3 { drive.value.folders.insert(any.isEmpty ? "d\(step % 7)" : "\(any)/d\(step % 7)") }
                case 12 where step % 3 == 0: if !any.isEmpty { drive.value.remove(any) }
                case 13, 14:
                    // Opened in Files, where it's shown in one that's open
                    if phone["d/" + any] != nil, seen.stamp(of: any) == nil { open(any) }
                case 15:
                    // Moved in Files, from one folder it knows to another
                    let to = known.randomElement(using: &dice)!
                    if let file, let there = phone["f/\(file)"], there.place == drive.value.files[file]!.folder, drive.value.folders.contains(to) {
                        drive.value.files[file]!.folder = to
                        phone[there.key]!.place = to
                        seen.add(there.key, in: to)
                        seen.touched(there.key)
                    }
                case 16:
                    // Made in Files
                    let above = known.randomElement(using: &dice)!, new = above.isEmpty ? "p\(step)" : "\(above)/p\(step)"
                    if drive.value.folders.contains(above), above.split(separator: "/").count < 3 {
                        drive.value.folders.insert(new)
                        phone["d/" + new] = Thing(key: "d/" + new, place: above, looks: new)
                        seen.add("d/" + new, in: above)
                        seen.start(new)
                    }
                case 17, 18: try await look(at: Array(known.shuffled(using: &dice).prefix(2)))
                default:
                    trouble.value = known.randomElement(using: &dice)
                    sudden.value = step % 3 == 0 ? known.randomElement(using: &dice) : nil
                    try await look()
                    (trouble.value, sudden.value) = (nil, nil)
                }
            }

            for _ in 0..<40 { try await look() }            // three files at a time are asked for
            let known = seen.folders(atMost: .max)
            XCTAssertGreaterThan(known.count, 5)
            for one in phone.values { XCTAssertTrue(drive.value.folders.contains(one.place), "\(one.key) is left of \(one.place), seed \(seed)") }
            for mark in known {
                XCTAssertTrue(drive.value.folders.contains(mark), "\(mark) isn't there any more, seed \(seed)")
                let there = drive.value.list(mark), here = phone.values.filter { $0.place == mark }
                for one in there.items { XCTAssertEqual(phone[one.key], one, "in \(mark), seed \(seed)") }
                if !there.isCut { XCTAssertEqual(Set(here.map(\.key)), Set(there.items.map(\.key)), "in \(mark), seed \(seed)") }
                for one in here where one.key.hasPrefix("f/") { XCTAssertEqual(drive.value.files[Int(one.key.dropFirst(2))!]?.folder, mark, "\(one.key), seed \(seed)") }
            }
            // Nothing has changed since: there's nothing to tell
            let quiet = try await FilesRound<Thing>.look(at: known.filter { !drive.value.list($0).isCut }, isAll: true, seen: seen, places: marks) { drive.value.list($0) } find: { drive.value.find($0) }
            XCTAssertEqual(quiet.changed, [])
            XCTAssertEqual(quiet.gone, [])
        }
    }

    func testOneFolderInTroubleDoesNotKeepBackTheOthers() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        seen.remember(["f/1"], in: "a")
        seen.remember(["f/2"], in: "b")
        seen.remember(["f/3"], in: "c")
        let round = try await FilesRound<Thing>.look(at: ["a", "b", "c"], isAll: true, seen: seen, places: marks) { mark in
            if mark == "a" { throw APIError.server(status: 500, message: "") }
            if mark == "b" { throw APIError.notFound("") }          // another account's
            return ([Thing(key: "f/4", place: "c", looks: "")], false)
        } find: { $0 == "f/3" ? Thing(key: "f/3", place: "e", looks: "") : nil }
        XCTAssertEqual(round.changed.map(\.key), ["f/4", "f/3"])
        XCTAssertEqual(round.gone, ["d/b", "f/2"], "With a folder goes what was in it")
        round.writeDown(in: seen, marks)
        XCTAssertEqual(seen.ids(in: "a"), ["f/1"], "Nothing is known of it, so nothing is said")
        XCTAssertEqual(seen.ids(in: "c"), ["f/4"])
        XCTAssertEqual(seen.ids(in: "e"), ["f/3"])
        XCTAssertFalse(seen.folders().contains("b"))
        // The NAS itself, or who's asking, is something else
        for error in [APIError.unreachable(""), .notSignedIn] {
            do {
                _ = try await FilesRound<Thing>.look(at: ["a", "c"], isAll: true, seen: seen) { _ in throw error } find: { _ in nil }
                XCTFail("\(error)")
            } catch { XCTAssertNotNil(error as? APIError) }
        }
    }

    /// iOS adds several files at once, and a look round can be under way meanwhile.
    func testFilesAddedSideBySide() async throws {
        let seen = FilesSeen(shelf: try folder())
        await withTaskGroup(of: Void.self) { group in
            for n in 1...100 {
                group.addTask { seen.add("f/\(n)", in: "Bills") }
                group.addTask { n % 2 == 0 ? seen.remember([], in: "Bills", stamp: "abc", known: []) : seen.untold("Bills") }
            }
        }
        XCTAssertEqual(seen.ids(in: "Bills").count, 100)
    }

    /// The NAS lists a folder that's gone as an empty one. For as long as it stays open in Files, iOS isn't to be told so
    /// again every time it's looked at.
    func testAFolderThatIsGoneIsNoNewsForLong() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        let one = Thing(key: "f/1", place: "Bills", looks: "")
        seen.opened("Bills", [one], isCut: false)
        XCTAssertFalse(seen.isNews([one], in: "Bills"))
        XCTAssertTrue(seen.isNews([Thing](), in: "Bills"))
        let round = try await FilesRound<Thing>.look(at: ["Bills"], isAll: false, seen: seen, places: marks) { _ in ([], false) } find: { _ in nil }
        XCTAssertEqual(round.gone, ["d/Bills", "f/1"])
        round.writeDown(in: seen, marks)
        XCTAssertFalse(seen.isNews([Thing](), in: "Bills"))
        XCTAssertTrue(seen.isNews([one], in: "Bills"), "It's back")
    }

    /// An empty folder that's deleted on the NAS lists just as it did before. That alone is no news, so it's
    /// asked for by itself: gone when the NAS doesn't have it, and nothing to tell when it does.
    func testAnEmptyFolderThatIsGone() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        seen.opened("Bills/Empty", [Thing](), isCut: false)
        XCTAssertFalse(seen.isNews([Thing](), in: "Bills/Empty"))
        let there = try await FilesRound<Thing>.look(at: ["Bills/Empty"], isAll: false, seen: seen, places: marks) { _ in ([], false) } find: {
            Thing(key: $0, place: "Bills", looks: "")
        }
        XCTAssertEqual(there.gone, [])
        XCTAssertEqual(there.changed, [])
        let round = try await FilesRound<Thing>.look(at: ["Bills/Empty"], isAll: false, seen: seen, places: marks) { _ in ([], false) } find: { _ in nil }
        XCTAssertEqual(round.gone, ["d/Bills/Empty"])
        XCTAssertEqual(round.changed, [])
    }

    /// A file that's added in Files while its folder is being listed isn't on that list yet, and isn't gone either.
    func testAFileAddedWhileItsFolderIsListed() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        seen.remember(["f/1"], in: "Bills")
        let one = Thing(key: "f/1", place: "Bills", looks: ""), two = Thing(key: "f/2", place: "Bills", looks: "")
        let round = try await FilesRound<Thing>.look(at: ["Bills"], isAll: true, seen: seen, places: marks) { _ in
            seen.add("f/2", in: "Bills")
            return ([one], false)
        } find: { $0 == "f/2" ? two : nil }
        XCTAssertEqual(round.gone, [])
        round.writeDown(in: seen, marks)
        XCTAssertEqual(seen.ids(in: "Bills"), ["f/1", "f/2"])
    }

    /// iOS keeps a folder that's gone until it has been told the same of all that was in it.
    func testWithAFolderGoesAllThatWasInIt() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        seen.remember(["d/Old", "d/New"], in: "")
        seen.remember(["f/1", "f/2", "d/Old/a"], in: "Old")
        seen.remember(["f/3"], in: "Old/a")
        seen.add("f/4", in: "Old/b/c")                             // found there, and never opened in Files
        seen.remember(["f/2"], in: "New")                          // moved there in Files
        var drive = Drive(folders: ["", "New"], files: [2: ("New", "two")])
        let round = try await FilesRound<Thing>.look(at: [""], isAll: false, seen: seen, places: marks) { [drive] in drive.list($0) } find: { [drive] in drive.find($0) }
        XCTAssertEqual(round.gone, ["d/Old", "d/Old/a", "d/Old/b", "d/Old/b/c", "f/1", "f/3", "f/4"])
        round.writeDown(in: seen, marks)
        XCTAssertEqual(Set(seen.folders()), ["", "New"])

        // One that goes on the web just after it was listed, and one deep in it, and before the one it's in is
        seen.add("f/5", in: "New/a/b")
        let old = Drive(folders: ["", "New", "New/a", "New/a/b"], files: [2: ("New", "two"), 5: ("New/a/b", "five")])
        drive = Drive()
        let next = try await FilesRound<Thing>.look(at: ["New/a/b", "New", ""], isAll: true, seen: seen, places: marks) { [drive] in ($0.isEmpty ? drive : old).list($0) } find: { [drive] in drive.find($0) }
        XCTAssertEqual(next.changed, [])
        XCTAssertEqual(next.gone, ["d/New", "d/New/a", "d/New/a/b", "f/2", "f/5"])
    }

    /// On the web a folder was deleted, and in Files another one got its name. Only the first is gone.
    func testAFolderWithTheNameOfOneThatIsGone() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        seen.remember(["d/Bills", "d/Bills new"], in: "")
        seen.remember(["f/1"], in: "Bills")
        seen.remember(["f/2"], in: "Bills new")
        marks.moved("Bills new", to: "Bills")
        XCTAssertNil(marks.path(of: "Bills"), "What's done to it mustn't be done to the other")
        let new = Thing(key: "d/Bills new", place: "", looks: "Bills"), two = Thing(key: "f/2", place: "Bills new", looks: "")
        let round = try await FilesRound<Thing>.look(at: ["", "Bills", "Bills new"], isAll: true, seen: seen, places: marks) { mark in
            guard marks.path(of: mark) != nil else { throw APIError.notFound("") }
            return ([mark.isEmpty ? new : two], false)
        } find: { _ in nil }
        XCTAssertEqual(round.gone, ["d/Bills", "f/1"])
        round.writeDown(in: seen, marks)
        // iOS can ask for it to be deleted, or hear that it's gone, once more
        marks.forget("Bills")
        XCTAssertEqual(Set(seen.folders()), ["", "Bills new"])
        XCTAssertEqual(marks.path(of: "Bills new"), "Bills")
        XCTAssertEqual(marks.mark(of: "Bills"), "Bills new")
    }

    /// iOS may end the extension before it has the answer. It asks from the same point again then.
    func testAnAnswerThatGotLostIsGivenAgain() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        let told = FilesTold(file: try folder().appendingPathComponent("told.json")), point = Data("1".utf8)
        seen.remember(["d/Bills", "d/Old"], in: "")
        seen.remember(["f/1", "f/2"], in: "Bills")
        seen.remember(["f/3"], in: "Old")
        let drive = Drive(folders: ["", "Bills"], files: [2: ("Bills", "two"), 4: ("Bills", "four")])
        func look() async throws -> FilesRound<Thing> {
            try await FilesRound.look(at: seen.folders(), isAll: true, seen: seen, places: marks) { drive.list($0) } find: { drive.find($0) }
        }
        XCTAssertFalse(told.isAskedAgain(from: point, seen))
        let first = try await look()
        XCTAssertEqual(first.gone, ["d/Old", "f/1", "f/3"])
        XCTAssertEqual(Set(first.changed.map(\.key)), ["d/Bills", "f/2", "f/4"])
        first.writeDown(in: seen, marks, told, from: point)

        XCTAssertTrue(told.isAskedAgain(from: point, seen))
        let again = try await look()
        XCTAssertEqual(again.gone, first.gone)
        XCTAssertEqual(Set(again.changed.map(\.key)), Set(first.changed.map(\.key)))
        again.writeDown(in: seen, marks, told, from: point)

        XCTAssertFalse(told.isAskedAgain(from: Data("2".utf8), seen), "It has got there")
        let quiet = try await look()
        XCTAssertEqual(quiet.changed, [])
        XCTAssertEqual(quiet.gone, [])
    }

    /// What's done in Files can be undone on the web before anybody looks. The folder is then as iOS was last told,
    /// and only iOS has it otherwise.
    func testWhatWasDoneInFilesAndUndoneOnTheWeb() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        let drive = Drive(folders: ["", "Bills", "Bills/Old", "Books"], files: [1: ("Bills", "one"), 2: ("Books", "two")])
        for mark in ["", "Bills", "Books"] { seen.opened(mark, drive.list(mark).items, isCut: false) }
        func look() async throws -> Set<String> {
            let round = try await FilesRound<Thing>.look(at: seen.folders(), isAll: true, seen: seen, places: marks) { drive.list($0) } find: { drive.find($0) }
            round.writeDown(in: seen, marks)
            return Set(round.changed.map(\.key))
        }
        let before = try await look()
        XCTAssertEqual(before, [])
        seen.touched("d/Bills/Old")             // deleted, and put back from the Trash
        let folder = try await look()
        XCTAssertEqual(folder, ["d/Bills/Old", "f/1"])
        seen.add("f/1", in: "Books")            // moved there, and back again
        seen.touched("f/1")
        let file = try await look()
        XCTAssertEqual(file, ["d/Bills/Old", "f/1", "f/2"])
        let after = try await look()
        XCTAssertEqual(after, [])
        XCTAssertEqual(seen.ids(in: "Books"), ["f/2"])
    }

    func testAFolderIsListedAgainWhenAFileWasMovedMeanwhile() async throws {
        let turns = Turns(), asked = Locked(0)
        let found = try await turns.between {
            asked.value += 1
            if asked.value == 1 { await turns.passed() }
            return asked.value
        }
        XCTAssertEqual(found, 2)
    }

    // ------------------------------------------------ new folders that wait for their name

    /// Files makes "untitled folder", and only then can somebody type what it's to be called.
    func testANewFolderWaitsUntilItHasItsName() throws {
        let unnamed = FoldersUnnamed(file: try folder().appendingPathComponent("unnamed.json")), now = Date.now
        func waits(_ id: String, _ name: String, _ later: TimeInterval) -> Bool { unnamed.waits(id, named: name, made: now, changed: now, at: now + later) }
        XCTAssertFalse(unnamed.isTime(at: now))
        XCTAssertTrue(waits("new/1", "untitled folder", 0))
        XCTAssertTrue(waits("new/1", "untitled folder", 1), "iOS asks when it likes")
        XCTAssertFalse(waits("new/1", "Paris", 2))
        XCTAssertFalse(waits("new/1", "Paris", 3), "nor does it when the NAS wasn't there the first time")
        // A name is another when the NAS would keep it as another
        XCTAssertTrue(waits("new/2", "Caf\u{e9}", 0))
        XCTAssertFalse(waits("new/2", "Cafe\u{301}", 1))
    }

    /// Nobody gives a name to one that's left as it is. It doesn't stay on the iPhone for that.
    func testAFolderThatNobodyNamesGoesAfterAWhile() throws {
        let file = try folder().appendingPathComponent("unnamed.json"), unnamed = FoldersUnnamed(file: file), now = Date.now, end = now + FoldersUnnamed.atMost
        func waits(_ unnamed: FoldersUnnamed, _ id: String, _ made: Date, _ at: Date) -> Bool {
            unnamed.waits(id, named: "untitled folder", made: made, changed: at, at: at)
        }
        XCTAssertTrue(waits(unnamed, "new/1", now, now))
        XCTAssertTrue(waits(unnamed, "new/2", now + 5, now + 5))
        XCTAssertTrue(waits(unnamed, "new/1", now, end - 1), "something was put into it, and that's no name")
        XCTAssertFalse(unnamed.isTime(at: end - 1))
        // iOS ends the extension as it likes, and the next one goes on from there
        let next = FoldersUnnamed(file: file)
        XCTAssertFalse(waits(next, "new/1", now, end))
        XCTAssertTrue(waits(next, "new/2", now + 5, end), "that one came later")
        XCTAssertTrue(next.isTime(at: end + 3600))
        XCTAssertFalse(next.isTime(at: end + 3600), "iOS is told once")
        XCTAssertFalse(waits(next, "new/2", now + 5, end + 3600), "and that one goes whenever it comes")
        // Nor does one wait for a clock that was put back
        XCTAssertTrue(waits(next, "new/3", now, now))
        XCTAssertFalse(waits(next, "new/3", now, now - 3600))
        XCTAssertLessThanOrEqual(FoldersUnnamed.atMost, 30)
    }

    /// A copy has its name already. iOS gives it the dates of what it was made from, and one from long ago while it's being copied.
    func testACopiedFolderDoesNotWaitForAName() throws {
        let unnamed = FoldersUnnamed(file: try folder().appendingPathComponent("unnamed.json")), now = Date.now, before = now - 3600
        for (made, changed) in [(before, before), (before, now), (now, before), (.distantPast, now)] as [(Date, Date)] {
            XCTAssertFalse(unnamed.waits("new/1", named: "Trip", made: made, changed: changed, at: now), "\(made) \(changed)")
        }
        XCTAssertFalse(unnamed.isTime(at: now + 3600), "nothing has waited")
        // Without a date it might be one that somebody is naming
        XCTAssertTrue(unnamed.waits("new/2", named: "untitled folder", made: nil, changed: nil, at: now))
    }

    /// Somebody who has opened Nasby isn't typing in Files. A folder from before goes by the name it has then, and signing out hears of it.
    func testAFolderFromBeforeTheAppWasOpenedDoesNotWait() throws {
        let unnamed = FoldersUnnamed(file: try folder().appendingPathComponent("unnamed.json")), now = Date.now
        func waits(_ id: String, made: TimeInterval?, at: TimeInterval) -> Bool {
            unnamed.waits(id, named: "untitled folder", made: made.map { now + $0 }, changed: made.map { now + $0 }, at: now + at)
        }
        XCTAssertTrue(waits("new/1", made: 0, at: 0))
        XCTAssertTrue(waits("new/2", made: nil, at: 1))
        unnamed.nobodyTypes(at: now + 5)
        XCTAssertFalse(waits("new/1", made: 0, at: 5))
        XCTAssertFalse(waits("new/2", made: nil, at: 5))
        XCTAssertFalse(waits("new/3", made: 4, at: 6), "iOS comes with that one only now")
        XCTAssertTrue(waits("new/4", made: 7, at: 7), "somebody has gone back to Files")
        XCTAssertTrue(unnamed.isTime(at: now + 8), "iOS may not have heard of it")
        XCTAssertFalse(unnamed.isTime(at: now + 8))
        XCTAssertFalse(waits("new/1", made: 0, at: 9), "it's off the list")
        XCTAssertTrue(waits("new/4", made: 7, at: 9))
        // The clock was put back since
        unnamed.nobodyTypes(at: now + 3600)
        XCTAssertTrue(waits("new/5", made: 10, at: 10))
    }

    /// As soon as it's in front, and once more before iOS is asked what hasn't been sent yet.
    @MainActor func testTheAppSaysThatNobodyIsTypingInFiles() async {
        func waits(_ made: Date) -> Bool { FoldersUnnamed().waits(UUID().uuidString, named: "untitled folder", made: made, changed: made) }
        var made = Date.now
        FilesApp.refresh()
        XCTAssertFalse(waits(made))
        made = .now
        _ = await FilesApp.shared.mayWait()
        XCTAssertFalse(waits(made))
    }

    /// iOS puts the extension to sleep a few seconds after it has last asked for something, and nothing in there goes on then.
    func testTheExtensionStaysAwakeWhileAFolderWaits() async throws {
        let unnamed = FoldersUnnamed(file: try folder().appendingPathComponent("unnamed.json")), watch = NamesAwaited()
        let given = Locked(0), over = Locked(0), asked = Locked<[Date]>([])
        func made(_ id: String, dueIn seconds: TimeInterval) {
            let made = Date.now + seconds - FoldersUnnamed.atMost
            XCTAssertTrue(unnamed.waits(id, named: "untitled folder", made: made, changed: made))
            watch.start(unnamed, time: { work in
                given.value += 1
                DispatchQueue.global().async { work(false); over.value += 1 }
            }, ask: { asked.value.append(.now) })
        }
        let start = Date.now
        made("new/1", dueIn: 0.5)
        made("new/2", dueIn: 2)
        XCTAssertEqual(given.value, 1, "that's enough for all of them")
        for _ in 0..<100 where over.value == 0 { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(over.value, 1, "it isn't kept awake for longer")
        XCTAssertEqual(asked.value.count, 2, "for each when it's due")
        for (asked, due) in zip(asked.value, [0.5, 2]) { XCTAssertTrue((due..<due + 3).contains(asked.timeIntervalSince(start)), "\(due)") }
        made("new/3", dueIn: 0.2)
        XCTAssertEqual(given.value, 2, "and for the next one again")
        for _ in 0..<100 where over.value == 1 { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(asked.value.count, 3)
        XCTAssertFalse(unnamed.isTime(at: .now + 3600), "none is left")
    }

    /// Nobody can be typing when iOS takes the time back: Files isn't in front. The folder goes while there's still somebody to send it.
    func testAFolderIsDueWhenIOSTakesTheTimeBack() async throws {
        let unnamed = FoldersUnnamed(file: try folder().appendingPathComponent("unnamed.json")), watch = NamesAwaited()
        let over = Locked(0), asked = Locked(0), work = Locked<(@Sendable (Bool) -> Void)?>(nil), now = Date.now
        func waits(_ id: String) -> Bool { unnamed.waits(id, named: "untitled folder", made: now, changed: now) }
        XCTAssertTrue(waits("new/1"))
        watch.start(unnamed, time: { given in
            work.value = given
            DispatchQueue.global().async { given(false); over.value += 1 }
        }, ask: { asked.value += 1 })
        try await Task.sleep(for: .milliseconds(200))
        XCTAssertEqual(asked.value, 0)
        XCTAssertTrue(waits("new/1"))
        work.value?(true)
        for _ in 0..<100 where over.value == 0 { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(over.value, 1)
        XCTAssertEqual(asked.value, 1)
        XCTAssertFalse(waits("new/1"))

        // Or it gives none
        let later = Date.now
        func waitsToo() -> Bool { unnamed.waits("new/2", named: "untitled folder", made: later, changed: later) }
        XCTAssertTrue(waitsToo())
        watch.start(unnamed, time: { given in DispatchQueue.global().async { given(true); over.value += 1 } }, ask: { asked.value += 1 })
        for _ in 0..<100 where over.value == 1 { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(asked.value, 2)
        XCTAssertFalse(waitsToo())
    }

    /// That may come in the very moment one is due and iOS is being told. Whatever is made later is waited for again.
    func testTheTimeIsAskedForAgainOnceIOSHasTakenItBack() async throws {
        let unnamed = FoldersUnnamed(file: try folder().appendingPathComponent("unnamed.json")), watch = NamesAwaited(), goOn = DispatchSemaphore(value: 0)
        let given = Locked(0), over = Locked(0), asked = Locked(0), work = Locked<(@Sendable (Bool) -> Void)?>(nil)
        func made(_ id: String, dueIn seconds: TimeInterval) {
            let made = Date.now + seconds - FoldersUnnamed.atMost
            XCTAssertTrue(unnamed.waits(id, named: "untitled folder", made: made, changed: made), id)
            watch.start(unnamed, time: { time in
                given.value += 1
                work.value = time
                DispatchQueue.global().async { time(false); over.value += 1 }
            }, ask: {
                asked.value += 1
                if asked.value == 1 { goOn.wait() }
            })
        }
        made("new/1", dueIn: 0.5)
        made("new/2", dueIn: 20)
        for _ in 0..<100 where asked.value == 0 { try await Task.sleep(for: .milliseconds(50)) }
        work.value?(true)
        goOn.signal()
        for _ in 0..<100 where over.value == 0 { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(over.value, 1)
        made("new/3", dueIn: FoldersUnnamed.atMost)
        XCTAssertEqual(given.value, 2)
        work.value?(true)
    }

    // ------------------------------------------------ what was shared with an account that's kept to some folders

    private static let shared = #"""
        {"folders": [{"id": 3, "path": "Docs/Shared", "created_at": "2026-12-01T10:00:00", "shared_by": "Kim"}, {"id": 4, "path": "Garden"}],
         "albums": [{"id": "x"}]}
        """#

    /// However many lists it's needed for, and no more is read of the answer than the paths.
    func testWhatIsSharedIsAskedForOnce() async {
        let folders = FoldersShared(), nas = nas(["/api/shared": (200, Self.shared)]), now = ContinuousClock.now
        async let one = folders.paths(by: nas, at: now), other = folders.paths(by: nas, at: now)
        let both = await [one, other], third = await folders.paths(by: nas, at: now + .seconds(1))
        XCTAssertEqual(both + [third], Array(repeating: ["Docs/Shared", "Garden"], count: 3))
        XCTAssertEqual(Scripted.asked.value, ["/api/shared"])
        // Somebody shares another one, and takes one back
        Scripted.says.value = ["/api/shared": (200, #"{"folders": [{"path": "Docs/Other"}]}"#)]
        let later = await folders.paths(by: nas, at: now + .seconds(30))
        XCTAssertEqual(later, ["Docs/Other"])
        XCTAssertEqual(Scripted.asked.value.count, 2)
    }

    func testWhatIsSharedIsForOneSignIn() async {
        let folders = FoldersShared(), nas = nas(["/api/shared": (200, Self.shared)])
        var paths = await folders.paths(by: nas)
        XCTAssertEqual(paths.count, 2)
        paths = await folders.paths(by: self.nas(["/api/shared": (200, #"{"folders": []}"#)], at: nas.base, token: "another"))
        XCTAssertEqual(paths, [])
    }

    /// Most lists can do without: nothing in them was shared, or it makes no difference. On an older NAS it never does.
    func testWhatIsSharedIsAskedForOnlyWhereItMatters() async {
        let folders = FoldersShared(), nas = nas(["/api/shared": (200, Self.shared)])
        func kept(_ rights: [String]?) -> Me { Me(name: "Mira", role: "viewer", owner: false, home: "Users/mira", folders: ["Docs/Own"], rights: rights) }
        func one(_ name: String, _ locked: Bool? = nil) -> BrowseFolder { BrowseFolder(name: name, files: 1, bytes: 1, locked: locked) }
        let all = Me(name: "Mira", role: "viewer", owner: false, home: "Users/mira", folders: [], rights: ["add"])
        for (list, above, me) in [([], "", kept(["add"])), ([one("2026", false), one("Safe", true)], "Docs/Own", kept(["add"])), ([one("Own")], "Docs", kept(["add"])),
                                  ([one("Shared")], "Docs", kept(nil)), ([one("Shared")], "Docs", all)] as [([BrowseFolder], String, Me)] {
            let paths = await folders.paths(for: list, in: above, as: me, by: nas)
            XCTAssertEqual(paths, [], above)
        }
        XCTAssertEqual(Scripted.asked.value, [])
        for (list, above) in [([one("Own"), one("Shared")], "Docs"), ([one("Docs"), one("Users")], "")] {
            let paths = await folders.paths(for: list, in: above, as: kept(["add"]), by: nas)
            XCTAssertEqual(paths, ["Docs/Shared", "Garden"], above)
        }
        XCTAssertEqual(Scripted.asked.value, ["/api/shared"])
    }

    /// Nothing is offered then that isn't sure, and the next list asks again.
    func testWithoutAnAnswerNothingIsShared() async {
        let folders = FoldersShared(), nas = nas(["/api/shared": (500, "Internal Server Error")])
        for says in [(500, "Internal Server Error"), (200, "<html>Welcome to our Wi-Fi</html>"), (404, #"{"detail": "Not Found"}"#)] {
            Scripted.says.value = ["/api/shared": says]
            let paths = await folders.paths(by: nas)
            XCTAssertEqual(paths, [], says.1)
        }
        Scripted.says.value = ["/api/shared": (200, Self.shared)]
        let paths = await folders.paths(by: nas)
        XCTAssertEqual(paths, ["Docs/Shared", "Garden"])
    }

    func testWhatHasBeenSentFromFiles() throws {
        let sent = FilesSent(shelf: try folder()), now = Date.now, changed = now.addingTimeInterval(-500)
        let note = FilesSent.Note(path: "Documents/a.pdf", size: 4, changed: changed, at: now)
        sent.keep(note, for: "new/1")
        XCTAssertEqual(sent.note(for: "new/1", size: 4, changed: changed), note)
        XCTAssertNil(sent.note(for: "new/2", size: 4, changed: changed))
        XCTAssertNil(sent.note(for: "new/1", size: 5, changed: changed), "Changed since")
        XCTAssertNil(sent.note(for: "new/1", size: 4, changed: now), "Changed since")
        // A week on, the old ones are swept out
        sent.keep(.init(path: "Documents/b.pdf", size: 4, changed: changed, at: now.addingTimeInterval(8 * 86_400)), for: "new/2")
        XCTAssertNil(sent.note(for: "new/1", size: 4, changed: changed))
        XCTAssertNotNil(sent.note(for: "new/2", size: 4, changed: changed))
    }

    func testTheSameFileInAFolder() throws {
        let there: BrowseResult = try NasbyClient.decode(Data(#"{"path": "", "folders": [], "files": [{"id": 1, "path": "a.pdf", "name": "a.pdf", "size": 4}]}"#.utf8))
        XCTAssertEqual(there.twin(of: "a.pdf", size: 4)?.id, 1)
        XCTAssertEqual(there.twin(of: "a.pdf", size: nil)?.id, 1)
        XCTAssertNil(there.twin(of: "a.pdf", size: 5))
        XCTAssertNil(there.twin(of: "b.pdf", size: 4))
        XCTAssertFalse(there.mayBeCut)
    }
}
