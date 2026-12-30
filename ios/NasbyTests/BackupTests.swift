import Photos
import SwiftUI
import XCTest
@testable import Nasby

/// The photo backup: whose it is, what counts as sent already, and what comes of a refusal.
final class BackupTests: XCTestCase {
    /// A NAS that says one thing to whatever it's asked. Nil: it isn't there.
    private final class Told: URLProtocol {
        static let says = Locked<(status: Int, text: String)?>(nil)
        /// What it says of these folders instead, or of one in some order: "Photos, newest".
        static let folders = Locked<[String: String]>([:])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            func asked(_ what: String) -> String { URLComponents(string: request.url?.absoluteString ?? "")?.queryItems?.first { $0.name == what }?.value ?? "" }
            let folder = asked("path"), of = Self.folders.value
            guard let url = request.url, let said = (of["\(folder), \(asked("sort"))"] ?? of[folder]).map({ (status: 200, text: $0) }) ?? Self.says.value,
                  let http = HTTPURLResponse(url: url, statusCode: said.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
                return
            }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(said.text.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ text: String, _ status: Int = 200, folders: [String: String] = [:]) -> NasbyClient {
        Told.says.value = (status, text)
        Told.folders.value = folders
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://nas.test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func emptyDefaults(_ name: String = #function) throws -> UserDefaults {
        let suite = "backup-tests-" + name
        UserDefaults.standard.removePersistentDomain(forName: suite)
        addTeardownBlock { UserDefaults.standard.removePersistentDomain(forName: suite) }
        return try XCTUnwrap(UserDefaults(suiteName: suite))
    }

    /// The app's own backup, somebody's for as long as the test takes.
    @MainActor private func backupInUse(by who: String = "BackupTests owner") -> PhotoBackup {
        let backup = PhotoBackup.shared, before = backup.who
        backup.belong(to: who, by: "one")
        addTeardownBlock { @MainActor in
            for one in [who, backup.who ?? who] { PhotoBackup.Choices()[one] = .init() }
            backup.belong(to: before, by: nil)
        }
        return backup
    }

    // Whose it is

    /// It once was the app's: whoever signed in next had this iPhone's photos sent to their NAS.
    func testEachAccountHasABackupOfItsOwn() throws {
        let choices = PhotoBackup.Choices(defaults: try emptyDefaults())
        XCTAssertEqual(choices.belong(to: "NAS-A owner", by: "one"), .init())
        choices["NAS-A owner"] = .init(isOn: true, folder: "Photos/Phone", videos: false, mobileData: true)

        XCTAssertEqual(choices.belong(to: nil, by: nil), .init(), "signed out")
        XCTAssertNil(choices.who)
        for other in ["NAS-B owner", "NAS-A account Ben"] {
            XCTAssertEqual(choices.belong(to: other, by: "two"), .init(), "\(other) starts with it off")
            _ = choices.belong(to: nil, by: nil)
        }
        XCTAssertEqual(choices.belong(to: "NAS-A owner", by: "three"), .init(isOn: true, folder: "Photos/Phone", videos: false, mobileData: true),
                       "and it's as it was when they're back")
        XCTAssertEqual(choices.who, "NAS-A owner")
    }

    func testABackupGoesWithAnAccountThatIsRenamed() throws {
        let choices = PhotoBackup.Choices(defaults: try emptyDefaults())
        _ = choices.belong(to: "NAS-A account Ben", by: "one")
        choices["NAS-A account Ben"] = .init(isOn: true, folder: "Photos/Ben")
        // Everything else that's kept by the name goes by this as well
        XCTAssertEqual(choices.former("NAS-A account Benjamin", by: "one"), "NAS-A account Ben")
        for (who, token) in [("NAS-A account Ben", "one"), ("NAS-A account Cleo", "two"), ("NAS-A account Cleo", nil)] { XCTAssertNil(choices.former(who, by: token), who) }
        XCTAssertEqual(choices.belong(to: "NAS-A account Benjamin", by: "one").folder, "Photos/Ben", "the same sign-in under another name")
        XCTAssertNil(choices.former("NAS-A account Benjamin", by: "one"), "it's only once that it's news")
        XCTAssertFalse(choices["NAS-A account Ben"].isOn)
        // Another sign-in is another person's, whatever the name was before
        XCTAssertEqual(choices.belong(to: "NAS-A account Cleo", by: "two"), .init())
        XCTAssertTrue(choices["NAS-A account Benjamin"].isOn)
    }

    func testTheOneBackupOfEarlierVersionsGoesToWhoeverIsSignedIn() throws {
        let defaults = try emptyDefaults()
        defaults.set(true, forKey: "backup.on")
        defaults.set("Photos/iPhone", forKey: "backup.folder")
        defaults.set(false, forKey: "backup.videos")
        let choices = PhotoBackup.Choices(defaults: defaults)
        XCTAssertEqual(choices.belong(to: "NAS-A owner", by: "one"), .init(isOn: true, folder: "Photos/iPhone", videos: false))
        XCTAssertNil(defaults.object(forKey: "backup.on"))
        _ = choices.belong(to: nil, by: nil)
        XCTAssertEqual(choices.belong(to: "NAS-B owner", by: "two"), .init(), "and to nobody after")
    }

    /// It looks again each time the app is opened. What Home says of it, and what can be done about it in Settings, went and came back.
    func testWhatIsTheMatterStaysWhileItOnlyLooksAgain() {
        let missed = PhotoBackup.Status.missed(2, why: "Too large.")
        var settled = PhotoBackup.Status.off
        let shown = [PhotoBackup.Status.checking, .gone, .checking, missed, .checking, .sending(left: 3), .upToDate, .checking, .off, .checking].map {
            settled = PhotoBackup.settled($0, after: settled)
            return settled
        }
        XCTAssertEqual(shown, [.off, .gone, .gone, missed, missed, .sending(left: 3), .upToDate, .upToDate, .off, .off])
    }

    // What has been sent

    func testAListIsForOneFolderOnNasby() {
        let name = PhotoBackup.listName(nas: "A", folder: "Photos/Phone backup")
        XCTAssertEqual(name, PhotoBackup.listName(nas: "A", folder: "Photos/Phone backup"))
        // These two had one list once, and what was in the one folder never went to the other
        XCTAssertNotEqual(name, PhotoBackup.listName(nas: "A", folder: "Photos/Phone-backup"))
        XCTAssertNotEqual(name, PhotoBackup.listName(nas: "B", folder: "Photos/Phone backup"))
        XCTAssertEqual(PhotoBackup.oldListName(host: "192.168.1.10", folder: "Photos/Phone"), "backup-192_168_1_10_Photos_Phone.txt")
        XCTAssertEqual(PhotoBackup.nas(of: "1F0C-22 account Mary Ann"), "1F0C-22")
    }

    func testAPhotoThatIsThereUnderAnotherNumberIsntSentAgain() {
        let there = ["IMG_0001.HEIC": 10, "IMG_0001 (2).HEIC": 20, "IMG_0002 (x).HEIC": 30, "IMG_0003": 40, "IMG_0003 (12)": 50].mapValues { PhotoBackup.Listed(size: $0) }
        func has(_ name: String, _ size: Int64) -> Bool { !PhotoBackup.alike(there, name, size).isEmpty }
        XCTAssertTrue(has("IMG_0001.HEIC", 10))
        XCTAssertTrue(has("IMG_0001.HEIC", 20), "the NAS numbered it")
        XCTAssertFalse(has("IMG_0001.HEIC", 30), "another photo of that name")
        XCTAssertFalse(has("IMG_0002.HEIC", 30))
        XCTAssertTrue(has("IMG_0003", 50))
        XCTAssertFalse(has("IMG_0004.HEIC", 10))
        XCTAssertTrue(PhotoBackup.alike([:], "IMG_0001.HEIC", 10).isEmpty)
    }

    /// The list stays on this iPhone whatever becomes of the NAS: it was set up anew, or somebody deleted the folder.
    func testAFolderThatIsntThereAnyMoreOrIsEmpty() async throws {
        func isGone(_ text: String, _ status: Int = 200) async throws -> Bool { try await PhotoBackup.isGone("Photos/Phone", on: nas(text, status)) }
        var gone = try await isGone(#"{"path": "Photos/Phone", "folders": [], "files": [], "missing": true}"#)
        XCTAssertTrue(gone)
        gone = try await isGone(#"{"path": "Photos/Phone", "folders": [], "files": []}"#)
        XCTAssertTrue(gone, "it's empty, or the NAS is from before it told the one from the other")
        gone = try await isGone(#"{"detail": "not found"}"#, 404)
        XCTAssertTrue(gone, "not this account's any more")

        gone = try await isGone(#"{"path": "Photos/Phone", "folders": [{"name": "2026", "files": 0, "bytes": 0, "mtime": null, "locked": false}], "files": []}"#)
        XCTAssertFalse(gone)
        gone = try await isGone(#"{"path": "Photos/Phone", "folders": [], "files": [{"id": 7, "path": "Photos/Phone/a.heic", "name": "a.heic", "size": 4}]}"#)
        XCTAssertFalse(gone)
        gone = try await isGone(#"{"path": "Photos/Phone", "folders": [], "files": [], "locked": true}"#)
        XCTAssertFalse(gone, "the owner has locked it, and the NAS doesn't tell what's in it")

        // One that doesn't answer has said nothing about the folder
        for (text, status) in [("Internal Server Error", 500), ("<html>Welcome to our Wi-Fi</html>", 200)] {
            let answer = try? await isGone(text, status)
            XCTAssertNil(answer)
        }
        let away = nas("")
        Told.says.value = nil
        let answer = try? await PhotoBackup.isGone("Photos/Phone", on: away)
        XCTAssertNil(answer)
    }

    /// Moved or deleted on the NAS in the middle of it: it was made again for the rest, and then all was up to date.
    func testAFolderThatGoesWhileSendingIsntMadeAgain() async throws {
        let folder = "Photos/Phone", month = "Photos/Phone/2026/2026-12"
        func listing(hasSent: Bool, _ text: String, _ folders: [String: String] = [:]) async throws -> [String: PhotoBackup.Listed] {
            try await PhotoBackup.listing(of: month, in: folder, hasSent: hasSent, on: nas(text, folders: folders))
        }
        // Earlier versions of Nasby don't say that it's missing
        for none in [#"{"path": "", "folders": [], "files": [], "missing": true}"#, #"{"path": "", "folders": [], "files": []}"#] {
            do {
                _ = try await listing(hasSent: true, none)
                XCTFail("what was sent there has gone with it")
            } catch is PhotoBackup.Gone {}
            var there = try await listing(hasSent: false, none)
            XCTAssertEqual(there, [:], "nothing was sent yet: it's made")
            there = try await listing(hasSent: true, none, [folder: #"{"path": "Photos/Phone", "folders": [{"name": "2025", "files": 0, "bytes": 0, "mtime": null, "locked": false}], "files": []}"#])
            XCTAssertEqual(there, [:], "the first photo of a month")
            there = try await listing(hasSent: true, none, [month: #"{"path": "Photos/Phone/2026/2026-12", "folders": [], "files": [{"id": 7, "path": "Photos/Phone/2026/2026-12/a.heic", "name": "a.heic", "size": 4}]}"#])
            XCTAssertEqual(there, ["a.heic": .init(size: 4, id: 7)])
        }
    }

    /// As the NAS tells of a year's folder. All that's on its disk is among them, also what it has no file of.
    private func year(_ months: (name: String, files: Int, locked: Bool)...) -> String {
        let folders = months.map { #"{"name": "\#($0.name)", "files": \#($0.files), "bytes": 0, "mtime": null, "locked": \#($0.locked)}"# }
        return #"{"path": "", "folders": [\#(folders.joined(separator: ", "))], "files": []}"#
    }
    /// What versions up to 0.26.0 say of a folder that isn't there, and of one that has nothing in it.
    private static let nothing = #"{"path": "", "folders": [], "files": []}"#
    /// What versions from 0.27.0 on say of a locked folder, and of all that's in it.
    private static let locked = #"{"path": "", "folders": [], "files": [], "locked": true}"#

    /// In a folder that Nasby doesn't index, or hasn't looked through yet, no file is listed. Whatever is there would be
    /// sent a second time.
    func testAMonthThatTheNASListsNothingOf() async throws {
        let sent: Set = ["Photos/Phone/2025/2025-07", "Photos/Phone/2026/2026-11", "Photos/Phone/2026/2026-12"]
        func unlisted(_ years: [String: String]) async throws -> String? {
            try await PhotoBackup.unlisted(sent, on: nas(Self.nothing, folders: Dictionary(uniqueKeysWithValues: years.map { ("Photos/Phone/\($0)", $1) })))
        }
        var month = try await unlisted(["2026": year(("2026-11", 0, false), ("2026-12", 0, false))])
        XCTAssertEqual(month, "Photos/Phone/2026/2026-12")
        month = try await unlisted(["2026": year(("2026-11", 3, false), ("2026-12", 12, false)), "2025": year(("2025-07", 0, false))])
        XCTAssertEqual(month, "Photos/Phone/2025/2025-07", "it hasn't got as far as that one yet")

        // That's what comparing is for: what was sent has gone, all of it or a month
        month = try await unlisted([:])
        XCTAssertNil(month)
        month = try await unlisted(["2026": year(("2026-12", 12, false))])
        XCTAssertNil(month)
        month = try await unlisted(["2026": year(("2026-10", 0, false), ("2026-12", 12, false))])
        XCTAssertNil(month, "nothing was ever sent to that one")
        // Nothing can be sent to a locked one. But once it's unlocked it takes Nasby a while to list what's in it
        month = try await unlisted(["2026": year(("2026-11", 0, true), ("2026-12", 12, false))])
        XCTAssertEqual(month, "Photos/Phone/2026/2026-11")
        month = try await unlisted(["2026": Self.locked])
        XCTAssertEqual(month, "Photos/Phone/2026/2026-12", "all of it is locked, and the NAS doesn't say what's in it")
        month = try await PhotoBackup.unlisted(sent, on: nas(#"{"detail": "not found"}"#, 404))
        XCTAssertNil(month, "not this account's any more")

        let away = nas("")
        Told.says.value = nil
        do {
            _ = try await PhotoBackup.unlisted(sent, on: away)
            XCTFail("one that doesn't answer has said nothing about it")
        } catch {}
    }

    /// An account that's kept to some folders isn't let at what's above them, not even to hear that it's there. It was asked for from the top
    /// down, and no photo ever got into a private folder.
    func testAMonthsFolderIsMadeInOneGo() async throws {
        let nas = FakeNAS.client(at: URL(string: "http://home.lan")!, with: "abc")
        addTeardownBlock { (FakeNAS.there.value, FakeNAS.sent.value) = ([:], []) }
        FakeNAS.there.value = ["http://home.lan": .init(refuses: ["/api/fs/folder": (409, "There's already something called 2026-12 here")])]
        FakeNAS.sent.value = []
        try await nas.ensureFolder("Users/mira/Phone/2026/2026-12")
        XCTAssertEqual(FakeNAS.sent.value.map(\.body), [["path": "Users/mira/Phone/2026", "name": "2026-12", "parents": true]], "the NAS makes those above it, too")
        FakeNAS.sent.value = []
        try await nas.ensureFolder("Paper")
        XCTAssertTrue(FakeNAS.sent.value.isEmpty, "it makes none at the top")
        FakeNAS.there.value["http://home.lan"]?.refuses = ["/api/fs/folder": (404, "That folder isn't there")]
        do {
            try await nas.ensureFolder("Users/kim/Phone/2026/2026-12")
            XCTFail("somebody else's")
        } catch APIError.notFound {}
    }

    /// The NAS lists 3,000 files of a folder at most, and which ones they are goes by the order.
    func testAMonthWithMoreThanTheNASLists() async throws {
        func files(_ names: [String]) -> String {
            #"{"path": "", "folders": [], "files": [\#(names.enumerated().map { #"{"id": \#($0), "path": "\#($1)", "name": "\#($1)", "size": 4}"# }.joined(separator: ", "))]}"#
        }
        let month = "Photos/Phone/2026/2026-12", first = (0..<3000).map { "a\($0).heic" }
        let all = [month: files(first), "\(month), newest": files(["new.heic"]), "\(month), oldest": files(["old.heic"]), "\(month), largest": files(["film.mov"])]
        var there = try await PhotoBackup.listing(of: month, in: "Photos/Phone", hasSent: true, on: nas(Self.nothing, folders: all))
        XCTAssertEqual(there.count, 3003)
        XCTAssertEqual(Set(there.keys).subtracting(first), ["new.heic", "old.heic", "film.mov"])
        there = try await PhotoBackup.listing(of: month, in: "Photos/Phone", hasSent: true,
                                              on: nas(Self.nothing, folders: all.merging([month: files(Array(first.dropLast()))]) { $1 }))
        XCTAssertEqual(there.count, 2999, "that's all there is")
    }

    func testAFolderThatIsGoneIsntUpToDate() {
        let words = PhotoBackup.words(.gone)
        XCTAssertFalse(words.contains("Up to date"))
        XCTAssertTrue(words.hasPrefix("The folder isn't on your NAS any more, or it's empty."))
    }

    /// The lists of what was sent to these folders: two photos to each.
    private func sentLists(_ folders: String...) throws -> [URL] {
        let shelf = try XCTUnwrap(FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first)
        let lists = folders.map { shelf.appendingPathComponent(PhotoBackup.listName(nas: "BackupTests", folder: $0)) }
        try FileManager.default.createDirectory(at: shelf, withIntermediateDirectories: true)
        for list in lists { try Data(Self.two.utf8).write(to: list) }
        addTeardownBlock { lists.forEach { try? FileManager.default.removeItem(at: $0) } }
        return lists
    }
    private static let two = "A1/L0/001\nB2/L0/001\n"

    /// "Send everything again" and "Compare with the NAS again".
    @MainActor func testComparingAgainForgetsWhatWasSentToThatFolder() async throws {
        let lists = try sentLists("Photos/Phone", "Photos/Other")
        let backup = backupInUse()
        backup.folder = "Photos/Phone"
        try await backup.compareAgain(on: nas(Self.nothing), months: ["Photos/Phone/2026/2026-12"])
        XCTAssertEqual(try String(contentsOf: lists[0], encoding: .utf8), "", "emptied, and still there: one of an earlier version would be taken up in its place")
        XCTAssertEqual(try String(contentsOf: lists[1], encoding: .utf8), Self.two, "another folder's stays")
    }

    /// It was made anew under the name it had: by the list from before nothing was left to send, and it stayed empty.
    @MainActor func testAFolderChosenAfterOneWasGoneGoesByWhatIsInIt() async throws {
        let lists = try sentLists("Photos/Phone", "Photos/Other", "Photos/Third")
        let backup = backupInUse()
        backup.folder = "Photos/Phone"
        try await backup.choose("Photos/Phone", isGone: true, on: nas(Self.nothing), months: [])
        XCTAssertEqual(backup.folder, "Photos/Phone")
        XCTAssertEqual(try String(contentsOf: lists[0], encoding: .utf8), "", "the same one")
        try await backup.choose("Photos/Other", isGone: true, on: nas(Self.nothing), months: [])
        XCTAssertEqual(backup.folder, "Photos/Other")
        XCTAssertEqual(try String(contentsOf: lists[1], encoding: .utf8), "", "one that was used earlier: the NAS may be from before that")
        try await backup.choose("Photos/Third", isGone: false, on: nas(Self.nothing), months: [])
        XCTAssertEqual(backup.folder, "Photos/Third")
        XCTAssertEqual(try String(contentsOf: lists[2], encoding: .utf8), Self.two, "nothing was gone: its list holds")
    }

    // What the account may do there

    private static let mayNot = "Your account can't add files to that folder any more. Choose another."

    private func mira(_ rights: [String]?, folders: [String] = [], home: String = "Users/mira") -> Me {
        Me(name: "Mira", role: "viewer", owner: false, home: home, folders: folders, rights: rights, admin: rights == nil ? nil : false)
    }

    /// Turned on, to a NAS that isn't there: in a simulator that's signed in to one, nothing is to go there from here.
    @MainActor private func backupTurnedOn(to folder: String, by who: String = "BackupTests owner") -> PhotoBackup {
        let defaults = UserDefaults.standard, before = defaults.string(forKey: Session.addressKey)
        defaults.set("http://nas.test:8484", forKey: Session.addressKey)
        addTeardownBlock { before.map { defaults.set($0, forKey: Session.addressKey) } ?? defaults.removeObject(forKey: Session.addressKey) }
        let backup = backupInUse(by: who)
        backup.folder = folder
        backup.isOn = true
        return backup
    }

    /// Waits until the backup has come to something.
    @MainActor private func settled(_ line: UInt = #line, _ isSo: (PhotoBackup.Status) -> Bool = { _ in true }) async {
        let backup = PhotoBackup.shared
        for _ in 0..<500 where [.off, .checking].contains(backup.status) || !isSo(backup.status) { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertTrue(isSo(backup.status), "It stays at \(backup.status)", line: line)
    }

    /// The switch was taken from the account. What was sent is still known when it has it again, and nobody has to do anything then.
    @MainActor func testItStopsAtAFolderTheAccountMayNotAddToAnyMore() async throws {
        let stopped = PhotoBackup.Status.stopped(Self.mayNot), lists = try sentLists("House/Phone"), backup = backupTurnedOn(to: "House/Phone")
        func now(_ rights: [String]) { backup.belong(to: "BackupTests owner", by: "one", as: mira(rights)) }
        now(["add"])
        await settled { $0 != stopped }
        now(["ask"])
        await settled { $0 == stopped }
        for again in [backup.look, backup.tryAgain, backup.run] {
            again()
            try await Task.sleep(for: .milliseconds(100))
            XCTAssertEqual(backup.status, stopped)
        }
        XCTAssertEqual(try String(contentsOf: lists[0], encoding: .utf8), Self.two)
        XCTAssertTrue(backup.isOn)
        XCTAssertEqual(backup.words, "Stopped: \(Self.mayNot)")
        XCTAssertEqual(PhotoBackup.notice(backup.status), "Photo backup has stopped. \(Self.mayNot)")

        now(["ask", "add"])
        await settled { $0 != stopped }
        now(["ask"])
        await settled { $0 == stopped }
        try await backup.choose("Users/mira/Phone", isGone: false, on: nas(Self.nothing))
        await settled { $0 != stopped }
        XCTAssertEqual(try String(contentsOf: lists[0], encoding: .utf8), Self.two, "it's gone by again when the folder is chosen again")
    }

    /// Whoever runs Nasby took the switch away, and moved the photos to where the account may add. Nasby lists nothing there yet, and all of
    /// them would be sent a second time.
    @MainActor func testAnotherFolderIsTakenOnceTheNASSaysWhatIsThere() async throws {
        let stopped = PhotoBackup.Status.stopped(Self.mayNot), lists = try sentLists("House/Phone", "Users/mira/Known")
        let backup = backupTurnedOn(to: "House/Phone"), some = year(("2026-12", 0, false)), all = year(("2026-12", 12, false))
        let there = nas(Self.nothing, folders: ["Users/mira/Moved/2026": some, "Users/mira/Known/2026": some, "Users/mira/Listed/2026": all])
        func choose(_ place: String, after was: String = "House/Phone", _ seen: Set<String>? = ["2026/2026-12"]) async throws -> String? {
            backup.folder = was
            backup.belong(to: "BackupTests owner", by: "one", as: mira(["ask"]))
            await settled { $0 == stopped }
            do {
                try await backup.choose(place, isGone: false, on: there, months: seen.map { Set($0.map { "\(place)/\($0)" }) })
            } catch { return error.localizedDescription }
            return nil
        }
        var words = try await choose("Users/mira/Moved")
        XCTAssertEqual(words, PhotoBackup.CantCompare.unlisted("Users/mira/Moved/2026/2026-12").errorDescription)
        XCTAssertEqual(backup.folder, "House/Phone")
        XCTAssertEqual(backup.status, stopped)
        Told.says.value = nil
        words = try await choose("Users/mira/Another")
        XCTAssertNotNil(words, "it doesn't answer")
        XCTAssertEqual(backup.folder, "House/Phone")
        Told.says.value = (200, Self.nothing)

        for (place, why) in [("Users/mira/Listed", "it says what's there"), ("Users/mira/New", "nothing is"), ("Users/mira/Known", "what was sent there is known here")] {
            words = try await choose(place)
            XCTAssertNil(words, why)
            XCTAssertEqual(backup.folder, place, why)
        }
        words = try await choose("Users/mira/Moved", after: "House/Unused")
        XCTAssertNil(words, "nothing was sent yet")
        XCTAssertEqual(backup.folder, "Users/mira/Moved")
        words = try await choose("Users/mira/Moved", nil)
        XCTAssertNil(words, "when they were taken is something only the photos say, and it isn't let at them")
        XCTAssertEqual(backup.folder, "Users/mira/Moved")
        for list in lists { XCTAssertEqual(try String(contentsOf: list, encoding: .utf8), Self.two, "nothing is sent again") }
    }

    /// Nothing on the page showed that the NAS is asked first: the folder before and "Stopped" stayed, and another one chosen meanwhile was dropped without a word.
    func testNoOtherFolderIsChosenWhileTheNASIsAskedAboutOne() {
        let stopped = PhotoBackup.Status.stopped(Self.mayNot)
        XCTAssertTrue(SettingsView.asksFirst(stopped, isComparing: true))
        XCTAssertFalse(SettingsView.asksFirst(stopped, isComparing: false), "nothing was chosen yet")
        // "Send everything again" has the wheel then, or "Compare with the NAS again"
        for status in [.gone, .upToDate, .checking, .stopped("The NAS is full")] as [PhotoBackup.Status] { XCTAssertFalse(SettingsView.asksFirst(status, isComparing: true)) }
    }

    /// The page's wheel and its shut rows were its own: left and opened again while the NAS was still being asked, it had neither.
    @MainActor func testThatTheNASIsAskedOutlastsThePage() async {
        let backup = backupTurnedOn(to: "Photos")
        for said in [nil, "The NAS isn't answering"] {
            let (answer, give) = AsyncStream.makeStream(of: String?.self)
            let asked = backup.comparing {
                for await one in answer { return one }
                return nil
            }
            XCTAssertTrue(backup.isComparing, "from the tap on")
            give.yield(said)
            let heard = await asked.value
            XCTAssertEqual(heard, said)
            XCTAssertFalse(backup.isComparing)
        }
    }

    /// The NAS calls a private folder after its account. When whoever runs Nasby gives that another name the folder gets it too, and
    /// the backup in there goes on: nobody has to do anything, and what was sent isn't sent again.
    @MainActor func testABackupInThePrivateFolderFollowsTheAccountsName() async throws {
        let stopped = PhotoBackup.Status.stopped(Self.mayNot), lists = try sentLists("Users/mira/Phone", "Users/mirabel/Phone")
        try Data("Z9/L0/001\n".utf8).write(to: lists[1])           // of another Mirabel, long ago
        let backup = backupTurnedOn(to: "Users/mira/Phone", by: "BackupTests account Mira")
        backup.belong(to: "BackupTests account Mira", by: "one", as: mira(["ask"]))
        await settled { $0 != stopped }
        backup.belong(to: "BackupTests account mirabel", by: "one", as: mira(["ask"], home: "Users/mirabel"))
        XCTAssertEqual(backup.folder, "Users/mirabel/Phone")
        XCTAssertTrue(backup.isOn)
        XCTAssertEqual(try String(contentsOf: lists[1], encoding: .utf8), Self.two)
        XCTAssertFalse(FileManager.default.fileExists(atPath: lists[0].path))
        await settled { $0 != stopped }
        // It's written down like that, for when iOS starts the app with no screen
        XCTAssertEqual(PhotoBackup.Choices()["BackupTests account mirabel"].folder, "Users/mirabel/Phone")
        // And called the same with a capital by now, which the NAS does without a new folder
        backup.belong(to: "BackupTests account Mirabel", by: "one", as: mira(["ask"], home: "Users/mirabel"))
        XCTAssertEqual(backup.folder, "Users/mirabel/Phone")
        XCTAssertEqual(try String(contentsOf: lists[1], encoding: .utf8), Self.two, "its list isn't put in its own place")
    }

    /// Any other folder is where it was: whatever is to be done about that one, the page says it.
    @MainActor func testABackupElsewhereStaysWhenTheAccountIsRenamed() throws {
        let lists = try sentLists("House/Phone"), me = mira(["add"], home: "Users/mirabel")
        let backup = backupTurnedOn(to: "House/Phone", by: "BackupTests account Mira")
        backup.belong(to: "BackupTests account mirabel", by: "one", as: me)
        XCTAssertEqual(backup.folder, "House/Phone")
        XCTAssertEqual(try String(contentsOf: lists[0], encoding: .utf8), Self.two)

        let choices = PhotoBackup.Choices(defaults: try emptyDefaults())
        func after(_ folder: String, _ me: Me?, was: String = "NAS-A account Mira") -> String {
            _ = choices.belong(to: was, by: "one")
            choices[was] = .init(isOn: true, folder: folder)
            return choices.belong(to: "NAS-A account mirabel", by: "one", as: me).folder
        }
        XCTAssertEqual(after("users/MIRA", me), "Users/mirabel", "the folder itself, however it's written")
        for other in ["Users/miranda/Phone", "Users/kim/Phone", "Users", "Photos/Users/mira", "mira/Phone", ""] { XCTAssertEqual(after(other, me), other) }
        XCTAssertEqual(after("Users/mira/Phone", me, was: "NAS-A owner"), "Users/mira/Phone")
        // The NAS leaves out what a folder's name can't end with
        XCTAssertEqual(after("Users/Sam Jr/Phone", me, was: "NAS-A account Sam Jr."), "Users/mirabel/Phone")
        // Where they're all kept can be deeper down
        XCTAssertEqual(after("Docs/Homes/Mira/Phone", mira(["add"], home: "Docs/Homes/mirabel")), "Docs/Homes/mirabel/Phone")
        // An older NAS, and one that hasn't said who this is: as it always was
        for older in [mira(nil, home: "Users/mirabel"), nil] { XCTAssertEqual(after("Users/mira/Phone", older), "Users/mira/Phone") }
        // Another sign-in is another person's
        _ = choices.belong(to: "NAS-A account Mira", by: "one")
        choices["NAS-A account Mira"] = .init(isOn: true, folder: "Users/mira/Phone")
        XCTAssertEqual(choices.belong(to: "NAS-A account cleo", by: "two", as: mira(["add"], home: "Users/cleo")), .init())
        XCTAssertEqual(choices["NAS-A account Mira"].folder, "Users/mira/Phone")
    }

    /// What a NAS without switches says holds nothing back and lets nothing go on, so there's nothing to do about it.
    func testOnlySwitchesAreNewsToTheBackup() {
        for (now, was) in [(mira(["add"]), nil), (mira(["add"]), mira(["ask"])), (mira(["add"]), mira(nil)), (mira(nil), mira(["ask"])),
                           (nil, mira(["ask"]))] as [(Me?, Me?)] {
            XCTAssertTrue(PhotoBackup.isNews(now, after: was), "\(now?.rights ?? []) after \(was?.rights ?? [])")
        }
        for (now, was) in [(nil, nil), (mira(nil), nil), (nil, mira(nil)), (mira(nil), mira(nil, folders: ["Docs"])), (mira(["add"]), mira(["add"]))] as [(Me?, Me?)] {
            XCTAssertFalse(PhotoBackup.isNews(now, after: was), "\(now?.rights ?? []) after \(was?.rights ?? [])")
        }
    }

    /// iOS starts the app at night with no screen, and away from home nobody says who this is. A NAS without switches says
    /// no itself, as it always has.
    @MainActor func testNothingIsHeldBackUntilTheNASHasSaidWhoThisIs() async {
        let backup = backupTurnedOn(to: "House/Phone")
        for me in [nil, mira(nil), mira(nil, folders: ["Docs"])] {
            backup.belong(to: "BackupTests owner", by: "one", as: me)
            backup.look()
            await settled { $0 != .stopped(Self.mayNot) }
        }
        // Signed out, and in again before the NAS has said more: it doesn't go by what was known before
        backup.belong(to: "BackupTests owner", by: "one", as: mira(["ask"]))
        await settled { $0 == .stopped(Self.mayNot) }
        backup.belong(to: nil, by: nil)
        backup.belong(to: "BackupTests owner", by: "two")
        await settled { $0 != .stopped(Self.mayNot) }
    }

    /// The app may know less than the NAS: somebody has just changed what the account may do.
    func testWhatTheNASsNoComesTo() async {
        let old = "This account can't add files to the NAS."
        XCTAssertEqual(PhotoBackup.refused(nil), old)
        XCTAssertEqual(PhotoBackup.refused(mira(nil)), old)
        XCTAssertEqual(PhotoBackup.refused(mira(["add"])), Self.mayNot)

        func trouble(for me: Me?, _ text: String, _ status: Int = 200) async -> PhotoBackup.Status? {
            await PhotoBackup.trouble(with: "House/Phone", for: me, on: nas(text, status))
        }
        let missing = #"{"path": "House/Phone", "folders": [], "files": [], "missing": true}"#
        let there = #"{"path": "House/Phone", "folders": [{"name": "2026", "files": 0, "bytes": 0, "mtime": null, "locked": false}], "files": []}"#
        for me in [nil, mira(nil), mira(["add"]), mira(["add"], folders: ["Docs"])] {
            let hasSwitches = me?.hasSwitches == true
            // To an account that may not open it (any more) the folder isn't there. "Send everything again", which is offered
            // for one that's gone, would only be turned down, and the list of what was sent would have gone for that
            var now = await trouble(for: me, #"{"detail": "not found"}"#, 404)
            XCTAssertEqual(now, hasSwitches ? .stopped(Self.mayNot) : .gone)
            now = await trouble(for: me, missing)
            XCTAssertEqual(now, .gone)
            now = await trouble(for: me, there)
            XCTAssertNil(now)
            now = await trouble(for: me, "Internal Server Error", 500)
            XCTAssertNil(now, "that says nothing about the folder")
        }
    }

    /// The button in Settings, and a folder that's chosen after one was gone. Without the list all of it would be sent
    /// once more, and the NAS keeps both.
    @MainActor func testTheListStaysWhereTheNASCantSayWhatIsThere() async throws {
        let lists = try sentLists("Photos/Phone", "Photos/Moved")
        let backup = backupInUse()
        backup.folder = "Photos/Phone"
        let there = nas(Self.nothing, folders: ["Photos/Phone/2026": year(("2026-12", 0, false)), "Photos/Moved/2026": year(("2026-12", 0, false))])
        func why(_ work: () async throws -> Void) async -> String? {
            do { try await work() } catch { return error.localizedDescription }
            return nil
        }
        var words = await why { try await backup.compareAgain(on: there, months: ["Photos/Phone/2026/2026-12"]) }
        XCTAssertEqual(words, PhotoBackup.CantCompare.unlisted("Photos/Phone/2026/2026-12").errorDescription)
        XCTAssertEqual(try String(contentsOf: lists[0], encoding: .utf8), Self.two)
        words = await why { try await backup.choose("Photos/Moved", isGone: true, on: there, months: ["Photos/Moved/2026/2026-12"]) }
        XCTAssertEqual(words, PhotoBackup.CantCompare.unlisted("Photos/Moved/2026/2026-12").errorDescription)
        XCTAssertEqual(words?.hasSuffix(" If the folder is empty, try again once it has been deleted."), true, "that may not be theirs to do")
        XCTAssertEqual(try String(contentsOf: lists[1], encoding: .utf8), Self.two)
        XCTAssertEqual(backup.folder, "Photos/Phone", "photos would go to the other one now, and all of them")

        words = await why { try await backup.compareAgain(on: nas(Self.locked), months: ["Photos/Phone/2026/2026-12"]) }
        XCTAssertEqual(words, PhotoBackup.CantCompare.unlisted("Photos/Phone/2026/2026-12").errorDescription)
        XCTAssertEqual(try String(contentsOf: lists[0], encoding: .utf8), Self.two, "it was locked after photos had gone there")

        Told.says.value = nil
        words = await why { try await backup.compareAgain(on: there, months: ["Photos/Phone/2025/2025-07"]) }
        XCTAssertNotNil(words, "it doesn't answer")
        XCTAssertEqual(try String(contentsOf: lists[0], encoding: .utf8), Self.two)
    }

    /// Which months to look at goes by when the photos were taken.
    @MainActor func testTheListStaysWhileThePhotosCantBeSeen() async throws {
        try XCTSkipIf([.authorized, .limited].contains(PHPhotoLibrary.authorizationStatus(for: .readWrite)), "This simulator lets the app see them")
        let lists = try sentLists("Photos/Phone")
        let backup = backupInUse()
        backup.folder = "Photos/Phone"
        do {
            try await backup.compareAgain(on: nas(Self.nothing))
            XCTFail("it has seen no photo")
        } catch { XCTAssertEqual(error.localizedDescription, "Nasby isn't allowed to see your photos.") }
        XCTAssertEqual(try String(contentsOf: lists[0], encoding: .utf8), Self.two)
    }

    /// The NAS leaves out what an account hides, so the app can't know that it's there.
    func testComparingSaysWhatMayBeSentOnceMore() {
        XCTAssertEqual(PhotoBackup.aboutComparing("Sends again.", hiding: false), "Sends again.")
        XCTAssertEqual(PhotoBackup.aboutComparing("Sends again.", hiding: true),
                       "Sends again. This account hides what's marked sensitive, so those photos may be sent once more.")
    }

    /// Somebody may delete photos here on the strength of it.
    func testItSaysWhatIsntCopied() {
        for videos in [true, false] {
            let about = PhotoBackup.about(videos: videos)
            XCTAssertTrue(about.contains("as they were taken"))
            for left in ["Live Photos", "edits", "hidden photos", "burst"] { XCTAssertTrue(about.contains(left), left) }
            XCTAssertEqual(about.contains("videos"), videos, "only when they're included")
            XCTAssertTrue(about.contains("a copy stays on the NAS if you delete its photo"))
        }
        for isLimited in [true, false] {
            let words = PhotoBackup.words(.upToDate, isLimited: isLimited, sent: 3)
            XCTAssertTrue(words.contains("as they were taken"), "and no more than that")
            XCTAssertTrue(words.contains("isn't copied"))
            XCTAssertTrue(words.hasSuffix(" Sent 3 just now."))
        }
    }

    /// Nobody goes looking in Settings for whether it still runs.
    func testHomeSaysWhenItNeedsSomebody() {
        let needy: [(PhotoBackup.Status, String)] = [
            (.needsAccess, "Photo backup isn't allowed to see your photos."),
            (.needsFolder, "Photo backup needs a folder on your NAS."),
            (.gone, "Photo backup has stopped. Its folder isn't on your NAS any more, or it's empty."),
            (.stopped("The NAS is full"), "Photo backup has stopped. The NAS is full."),
            (.stopped("This account can't add files to the NAS."), "Photo backup has stopped. This account can't add files to the NAS."),
            (.missed(1, why: "It didn't arrive whole."), "Photo backup: 1 photo or video couldn't be sent."),
            (.missed(1204, why: "It didn't arrive whole."), "Photo backup: \(1204.formatted()) photos or videos couldn't be sent."),
        ]
        for (status, words) in needy { XCTAssertEqual(PhotoBackup.notice(status), words) }
        // It was never turned on, it's at it, or it goes on by itself
        for status in [.off, .signedOut, .checking, .sending(left: 2), .waitingForWiFi(left: 2), .upToDate, .away("Your Nasby isn't answering.")] as [PhotoBackup.Status] {
            XCTAssertNil(PhotoBackup.notice(status))
        }
        XCTAssertEqual(PhotoBackup.words(.missed(2, why: "The NAS is full")), "2 photos or videos couldn't be sent. The NAS is full.")
        XCTAssertEqual(PhotoBackup.words(.away("Your Nasby isn't answering.")), "Waiting: Your Nasby isn't answering.")
        XCTAssertEqual(PhotoBackup.words(.stopped("The NAS is full")), "Stopped: The NAS is full.")
    }

    /// Settings is long, and the backup isn't at its top.
    @MainActor func testWhatHomeSaysLeadsToTheBackup() async throws {
        backupInUse().isOn = true
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 390, height: 600)
        window.rootViewController = UIHostingController(rootView: NavigationStack { SettingsView(atBackup: true) }.environment(Session(signedInTo: nas("{}"))))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func scrolled(_ view: UIView) -> CGFloat { (view as? UIScrollView)?.contentOffset.y ?? view.subviews.map(scrolled).max() ?? 0 }
        for _ in 0..<100 where scrolled(window) < 300 { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertGreaterThan(scrolled(window), 300)
    }

    // What couldn't be sent

    /// It stopped at the first, and no photo older than that was ever sent.
    func testAVideoThatDoesntFitOnTheIPhoneGoesLast() throws {
        let noRoom = "This \(ThisDevice.name) has no room left for the copy that's sent."
        var setbacks = PhotoBackup.Setbacks(in: try emptyDefaults())
        XCTAssertEqual(setbacks.lookAgain(["A", "B", "C", "D", "E", "F"]), ["A", "B", "C", "D", "E", "F"])
        XCTAssertFalse(setbacks.noRoom(for: "A", beside: 0))
        XCTAssertFalse(setbacks.areEnough, "the others may fit")
        XCTAssertEqual(setbacks.skipped, ["A"])
        XCTAssertEqual(setbacks.why, noRoom)
        XCTAssertFalse(setbacks.noRoom(for: "B", beside: 0))
        setbacks.hasRoom()
        XCTAssertFalse(setbacks.noRoom(for: "C", beside: 0))
        XCTAssertFalse(setbacks.noRoom(for: "D", beside: 0))
        XCTAssertFalse(setbacks.areEnough, "not three in a row")
        XCTAssertFalse(setbacks.noRoom(for: "E", beside: 0))
        XCTAssertTrue(setbacks.areEnough, "the iPhone is full")
        XCTAssertEqual(setbacks.why, noRoom)
        XCTAssertEqual(setbacks.lookAgain(["A", "B", "C", "D", "E", "F"]), ["F", "A", "B", "C", "D", "E"])
        XCTAssertFalse(setbacks.areEnough)
        XCTAssertTrue(setbacks.skipped.isEmpty)
    }

    /// What was being sent took the room. It was put off to the next look, and Home said that the backup had stopped.
    func testWhatDoesntFitBesideOthersWaitsForThem() throws {
        var setbacks = PhotoBackup.Setbacks(in: try emptyDefaults())
        XCTAssertEqual(setbacks.lookAgain(["A", "B"]), ["A", "B"])
        for flying in [3, 2, 1] { XCTAssertTrue(setbacks.noRoom(for: "A", beside: flying), "it may fit when one of them has arrived") }
        XCTAssertFalse(setbacks.areEnough, "it goes on by itself")
        XCTAssertTrue(setbacks.skipped.isEmpty)
        XCTAssertFalse(setbacks.noRoom(for: "A", beside: 0))
        XCTAssertEqual(setbacks.skipped, ["A"], "all the room there is isn't enough")
    }

    /// The photo library puts an error of its own around what went wrong.
    func testNoRoomIsKnownHoweverItIsSaid() {
        let full = NSError(domain: NSCocoaErrorDomain, code: NSFileWriteOutOfSpaceError)
        func wrapped(_ error: Error, _ code: Int = -1) -> NSError { NSError(domain: PHPhotosErrorDomain, code: code, userInfo: [NSUnderlyingErrorKey: error]) }
        for error in [full, wrapped(full), wrapped(wrapped(full)), NSError(domain: NSPOSIXErrorDomain, code: Int(ENOSPC)),
                      NSError(domain: PHPhotosErrorDomain, code: PHPhotosError.notEnoughSpace.rawValue)] {
            XCTAssertTrue(PhotoBackup.isNoRoom(error), "\(error)")
        }
        for error in [NSError(domain: NSCocoaErrorDomain, code: NSFileNoSuchFileError), wrapped(NSError(domain: NSCocoaErrorDomain, code: NSUserCancelledError)),
                      NSError(domain: PHPhotosErrorDomain, code: -1), URLError(.timedOut) as NSError] {
            XCTAssertFalse(PhotoBackup.isNoRoom(error), "\(error)")
        }
    }

    /// Say the month they were taken in is locked: each look began with the same three, and got no further.
    func testWhatTheNASTurnsDownThreeTimesInARowGoesLast() throws {
        let all = ["A", "B", "C", "D", "E", "F", "G", "H"]
        var setbacks = PhotoBackup.Setbacks(in: try emptyDefaults())
        XCTAssertEqual(setbacks.lookAgain(all), all)
        for id in ["A", "B", "C"] { XCTAssertTrue(setbacks.turnedDown(id, "That's in a locked folder"), "it's tried once more") }
        XCTAssertTrue(setbacks.areEnough)
        XCTAssertEqual(setbacks.why, "That's in a locked folder")
        XCTAssertEqual(setbacks.lookAgain(all), ["D", "E", "F", "G", "H", "A", "B", "C"])
        for id in ["D", "E", "F"] { XCTAssertTrue(setbacks.turnedDown(id, "That's in a locked folder")) }
        XCTAssertEqual(setbacks.lookAgain(all), ["G", "H", "A", "B", "C", "D", "E", "F"], "and it doesn't go back and forth between the two")
        for id in ["A", "B", "C"] { XCTAssertTrue(setbacks.turnedDown(id, "That's in a locked folder")) }
        XCTAssertEqual(setbacks.lookAgain(["G", "H", "A", "C", "D", "E", "F"]), ["G", "H", "D", "E", "F", "A", "C"], "each has its turn, and B was deleted")

        // One by itself is tried again after the others, and one that arrives puts an end to the row
        XCTAssertTrue(setbacks.turnedDown("G", "It didn't arrive whole."))
        XCTAssertTrue(setbacks.turnedDown("H", "It didn't arrive whole."))
        setbacks.arrived("H")
        XCTAssertFalse(setbacks.turnedDown("G", "It didn't arrive whole."))
        XCTAssertFalse(setbacks.areEnough)
        XCTAssertEqual(setbacks.skipped, ["G"])
    }

    /// iOS closes the app between two nights. It began with the same three each time, and stopped at them.
    func testWhatGoesLastDoesSoInAnAppThatWasClosed() throws {
        let defaults = try emptyDefaults(), all = ["A", "B", "C", "D", "E", "F"]
        var setbacks = PhotoBackup.Setbacks(in: defaults)
        XCTAssertEqual(setbacks.lookAgain(all), all)
        for id in ["A", "B", "C"] { XCTAssertFalse(setbacks.noRoom(for: id, beside: 0)) }
        XCTAssertTrue(setbacks.areEnough)

        setbacks = .init(in: defaults)
        XCTAssertFalse(setbacks.areEnough, "there may be room by now")
        XCTAssertEqual(setbacks.lookAgain(all), ["D", "E", "F", "A", "B", "C"])
        XCTAssertTrue(setbacks.skipped.isEmpty, "they're tried again all the same")
        XCTAssertTrue(setbacks.turnedDown("D", "That's in a locked folder"))

        setbacks = .init(in: defaults)
        XCTAssertEqual(setbacks.lookAgain(["A", "C", "D", "E", "F"]), ["E", "F", "A", "C", "D"], "the latest last, and B has gone meanwhile")
    }

    /// Each time the app was opened, and every night, it was fetched, copied and sent in full, only to be turned down.
    func testWhatIsTooLargeIsWrittenDown() throws {
        let defaults = try emptyDefaults(), all = ["A", "B", "C"], words = "That file is bigger than 20 GB"
        func kept(_ list: String = "backup-1.txt", _ address: String = "http://nas.test:8484") -> PhotoBackup.TooLarge { .init(list: list, address: address, in: defaults) }
        var large = kept(), setbacks = PhotoBackup.Setbacks(in: defaults)
        XCTAssertEqual(setbacks.lookAgain(all, tooLarge: large), all)
        large.add("B", words, in: defaults)
        XCTAssertEqual(setbacks.lookAgain(all, tooLarge: large), ["A", "C"])

        // The app was started again
        setbacks = .init(in: defaults)
        XCTAssertEqual(setbacks.lookAgain(all, tooLarge: kept()), ["A", "C"])
        XCTAssertEqual(setbacks.skipped, ["B"], "it isn't up to date without it")
        XCTAssertEqual(setbacks.why, words)
        XCTAssertFalse(setbacks.areEnough)
        XCTAssertEqual(setbacks.lookAgain(["A"], tooLarge: kept()), ["A"])
        XCTAssertTrue(setbacks.skipped.isEmpty, "deleted from the iPhone since")

        // Another folder may be on another drive, and another address another way to the NAS
        for other in [("backup-2.txt", "http://nas.test:8484"), ("backup-1.txt", "https://nas.example")] {
            large = kept()
            large.add("B", words, in: defaults)
            XCTAssertEqual(kept().ids, ["B"])
            XCTAssertTrue(kept(other.0, other.1).ids.isEmpty)
            XCTAssertTrue(kept().ids.isEmpty, "and it's tried again also when it's back to the one before")
        }
        large = kept()
        large.add("B", words, in: defaults)
        PhotoBackup.TooLarge.forget(in: defaults)
        XCTAssertTrue(kept().ids.isEmpty)
    }

    /// From the NAS's answer to the button in Settings.
    @MainActor func testWhatIsTooLargeWaitsForTryAgainNow() async throws {
        let defaults = UserDefaults.standard, before = defaults.string(forKey: Session.addressKey), address = "http://nas.test:8484"
        defaults.set(address, forKey: Session.addressKey)
        defer {
            PhotoBackup.TooLarge.forget(in: defaults)
            defaults.removeObject(forKey: "backup.late")
            before.map { defaults.set($0, forKey: Session.addressKey) } ?? defaults.removeObject(forKey: Session.addressKey)
        }
        let backup = backupInUse()
        backup.folder = "Photos/Phone"
        let list = PhotoBackup.listName(nas: "BackupTests", folder: "Photos/Phone")
        func finish(_ id: String, _ outcome: BackupWire.Outcome, on list: String) {
            backup.finished(PhotoBackup.Ticket(asset: id, file: "none", folder: "Photos/Phone/2026/2026-12", name: id, size: 4, list: list).text, outcome)
        }
        var kept: Set<String> { PhotoBackup.TooLarge(list: list, address: address, in: defaults).ids }
        finish("A", .refused(.server(status: 413, message: "That file is bigger than 20 GB")), on: list)
        finish("B", .refused(.server(status: 507, message: "The NAS is full")), on: list)
        finish("C", .refused(.server(status: 413, message: "That file is bigger than 20 GB")), on: "somebody else's")
        XCTAssertEqual(kept, ["A"])
        backup.look()
        XCTAssertEqual(kept, ["A"])
        backup.tryAgain()
        XCTAssertTrue(kept.isEmpty)
        finish("A", .refused(.server(status: 413, message: "That file is bigger than 20 GB")), on: list)
        try await backup.compareAgain(on: nas(Self.nothing), months: [])
        XCTAssertTrue(kept.isEmpty)
    }

    func testAnUploadSaysWhatItWasForToAnAppStartedAgain() throws {
        let ticket = PhotoBackup.Ticket(asset: "A1/L0/001", file: "copy", folder: "Photos/2026/2026-12", name: "a\nb.heic", size: 12, list: "backup-1.txt")
        XCTAssertEqual(PhotoBackup.Ticket(ticket.text), ticket)
        // One that an earlier version lined up
        let old = try XCTUnwrap(PhotoBackup.Ticket("A1/L0/001\n/var/tmp/backup/X-IMG_1.HEIC\nPhotos/2026/2026-12\nIMG_1.HEIC\n77"))
        XCTAssertEqual(old.name, "IMG_1.HEIC")
        XCTAssertEqual(old.size, 77)
        XCTAssertNil(old.list)
        XCTAssertNil(PhotoBackup.Ticket("something else"))
    }

    func testNamesTheNASTakes() {
        XCTAssertEqual(PhotoBackup.nameOnNAS("IMG_0001.HEIC"), "IMG_0001.HEIC")
        XCTAssertEqual(PhotoBackup.nameOnNAS("Screen Shot 2026-01-02 at 10:15:00.png"), "Screen Shot 2026-01-02 at 10-15-00.png")
        XCTAssertEqual(PhotoBackup.nameOnNAS("a/b\\c?.jpg"), "a-b-c-.jpg")
        XCTAssertEqual(PhotoBackup.nameOnNAS(".jpg"), "Photo")
        XCTAssertEqual(PhotoBackup.nameOnNAS("  "), "Photo")
        let long = PhotoBackup.nameOnNAS(String(repeating: "x", count: 400) + ".jpeg")
        XCTAssertLessThanOrEqual(long.count, 200)
        XCTAssertTrue(long.hasSuffix("x.jpeg"))
        let day = DateComponents(calendar: .init(identifier: .gregorian), year: 2026, month: 3, day: 9).date!
        XCTAssertEqual(PhotoBackup.month(of: day, in: "Photos/Phone"), "Photos/Phone/2026/2026-03")
    }

    // How much at a time, and what comes of an answer

    func testMoreAreLinedUpWhileTheAppIsPutAway() {
        XCTAssertTrue(PhotoBackup.isRoom(1, bytes: 9_000_000_000, putAway: false))
        XCTAssertFalse(PhotoBackup.isRoom(2, bytes: 0, putAway: false))
        XCTAssertTrue(PhotoBackup.isRoom(2, bytes: 5_000_000, putAway: true))
        XCTAssertFalse(PhotoBackup.isRoom(2, bytes: 900_000_000, putAway: true), "copies of videos fill an iPhone")
        XCTAssertFalse(PhotoBackup.isRoom(20, bytes: 0, putAway: true))
    }

    func testWhatTheNASSaysToAnUpload() throws {
        func answer(_ status: Int, _ body: String = "") throws -> BackupWire.Outcome {
            let url = try XCTUnwrap(URL(string: "http://nas.local/api/fs/upload"))
            return BackupWire.outcome(HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil), Data(body.utf8), nil)
        }
        XCTAssertEqual(try answer(200, #"{"path": "Photos/a.heic", "bytes": 3}"#), .sent(3))
        XCTAssertEqual(try answer(200, "<html>Welcome to our Wi-Fi</html>"), .refused(.notNasby), "not the NAS's words, so not sent")
        XCTAssertEqual(try answer(404, "<html>Not here</html>"), .refused(.unreachable("Something else answered at your Nasby's address.")))
        XCTAssertEqual(try answer(400, #"{"detail": "Upload into an existing folder"}"#), .refused(.server(status: 400, message: "Upload into an existing folder")))
        XCTAssertEqual(try answer(403, #"{"detail": "No"}"#), .refused(.notAllowed("No")))
        XCTAssertEqual(try answer(401, #"{"detail": "Sign in"}"#), .refused(.notSignedIn))
        XCTAssertEqual(try answer(500, "Internal Server Error"), .refused(.server(status: 500, message: "Nasby had a problem (500).")))
        XCTAssertEqual(try answer(413, #"{"detail": "That file is bigger than 20 GB"}"#), .refused(.server(status: 413, message: "That file is bigger than 20 GB")))
        XCTAssertEqual(try answer(413, "<html>413 Request Entity Too Large</html>"),
                       .refused(.server(status: 413, message: "Something on the way to your NAS doesn't let files this big through.")), "a proxy's, not the NAS's")
        // What the NAS won't look at at all it refuses with a list, an entry for each thing that's wrong
        XCTAssertEqual(try answer(422, #"{"detail": [{"type": "string_too_long", "loc": ["query", "q"], "msg": "String should have at most 500 characters", "input": "a", "ctx": {"max_length": 500}}]}"#),
                       .refused(.server(status: 422, message: "That's too long. Use 500 characters at most.")))
        XCTAssertEqual(try answer(422, #"{"detail": [{"type": "int_parsing", "loc": ["query", "limit"], "msg": "Input should be a valid integer", "input": "x"}, {"type": "missing", "msg": "Field required"}]}"#),
                       .refused(.server(status: 422, message: "Input should be a valid integer")))
        XCTAssertEqual(try answer(422, #"{"detail": []}"#), .refused(.server(status: 422, message: "Nasby had a problem (422).")))
        XCTAssertEqual(BackupWire.outcome(nil, Data(), URLError(.cancelled)), .cancelled)
        XCTAssertEqual(BackupWire.outcome(nil, Data(), nil), .lost("Your Nasby didn't answer."))
    }
}
