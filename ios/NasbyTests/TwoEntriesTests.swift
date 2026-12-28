import XCTest
@testable import Nasby

/// One NAS that the app has taken for two, each at an address of its own, with something kept for the one that isn't in use.
@MainActor
final class TwoEntriesTests: XCTestCase {
    private func doubt(_ work: () async throws -> Void) async -> Session.Doubt? {
        do {
            try await work()
            return nil
        } catch {
            return error as? Session.Doubt
        }
    }

    private static var support: URL { FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0] }

    /// Signed in at home. Under the NAS's other address the app keeps the owner's photo backup, with what it has sent, and a scan.
    private func twice(in app: FakeApp) async throws -> (session: Session, here: String, there: String) {
        let nas = FakeNAS.NAS(people: ["abc": FakeNAS.owner]), (one, other) = (UUID().uuidString, UUID().uuidString)
        FakeNAS.there.value = ["http://home.lan": nas, "http://away.lan": nas]
        app.defaults.set(["http://home.lan": one, "http://away.lan": other], forKey: Session.idsKey)
        let (here, there) = ("\(one) owner", "\(other) owner")
        let lists = [one, other].map { Self.support.appendingPathComponent(PhotoBackup.listName(nas: $0, folder: "Photos")) }
        addTeardownBlock { @MainActor in
            for account in [here, there] { PhotoBackup.Choices()[account] = .init() }
            lists.forEach { try? FileManager.default.removeItem(at: $0) }
        }
        PhotoBackup.Choices()[there] = .init(isOn: true, folder: "Photos")
        try Data("photo-1\n".utf8).write(to: lists[1])
        try app.scan(for: there)
        let session = await app.opened()
        XCTAssertEqual(PhotoBackup.shared.who, here)
        XCTAssertFalse(PhotoBackup.shared.isOn)
        return (session, here, there)
    }

    /// The NAS took the sign-in at its other address, and the app went on there with the backup off and without the scan, and said nothing.
    func testItIsAskedWhetherWhatIsKeptAtTheOtherAddressIsThisOnes() async throws {
        let app = FakeApp(for: self), (session, _, there) = try await twice(in: app)
        let asks = await doubt { try await session.changeAddress(to: "away.lan") }
        XCTAssertEqual(asks?.about, .sameNAS)
        XCTAssertEqual(asks?.title, "Is this the Nasby you used at away.lan before?")
        XCTAssertEqual(asks?.words, "For a Nasby at that address the app keeps photo backup and what hasn't been sent yet. If it's this one, the app carries on with that. "
                       + "If it was another one, nothing is taken along.")
        XCTAssertEqual(session.address, "http://home.lan", "Nothing has changed")
        XCTAssertFalse(PhotoBackup.shared.isOn)
        XCTAssertTrue(PhotoBackup.Choices()[there].isOn)
        XCTAssertEqual(app.scans.all(of: there, signIn: nil).count, 1)
    }

    func testAYesCarriesOnWithAllOfIt() async throws {
        let app = FakeApp(for: self), (session, here, there) = try await twice(in: app)
        try await session.changeAddress(to: "away.lan", despite: [.sameNAS])
        XCTAssertEqual(session.address, "http://away.lan")
        XCTAssertEqual(PhotoBackup.shared.who, here)
        XCTAssertTrue(PhotoBackup.shared.isOn)
        XCTAssertEqual(PhotoBackup.shared.folder, "Photos")
        XCTAssertEqual(PhotoBackup.Choices()[there], .init(), "It's this account's here, and nobody's there")
        let lists = [here, there].map { Self.support.appendingPathComponent(PhotoBackup.listName(nas: PhotoBackup.nas(of: $0), folder: "Photos")) }
        XCTAssertEqual(try String(contentsOf: lists[0], encoding: .utf8), "photo-1\n", "What was sent isn't sent again")
        XCTAssertFalse(FileManager.default.fileExists(atPath: lists[1].path))
        let scans = app.scans.all(of: here, signIn: nil)
        XCTAssertEqual(scans.count, 1)
        XCTAssertNotEqual(scans.first?.asksFirst, true, "It was said yes to")
        XCTAssertTrue(app.scans.all(of: there, signIn: nil).isEmpty)
        XCTAssertEqual(session.nasID(for: URL(string: "http://away.lan")!), PhotoBackup.nas(of: here))
        XCTAssertEqual(session.nasID(for: URL(string: "http://home.lan")!), PhotoBackup.nas(of: here))
    }

    /// Another Nasby was at that address before. What's kept for it stays with it while another address leads there, and it's asked about once.
    func testANoTakesNothingAlongAndIsAskedOnce() async throws {
        let app = FakeApp(for: self), (session, here, there) = try await twice(in: app)
        FakeNAS.there.value["http://third.lan"] = FakeNAS.there.value["http://home.lan"]
        var known = try XCTUnwrap(app.defaults.dictionary(forKey: Session.idsKey) as? [String: String])
        known["http://third.lan"] = PhotoBackup.nas(of: there)
        app.defaults.set(known, forKey: Session.idsKey)

        try await session.changeAddress(to: "away.lan", despite: [.otherNAS, .signingOut])
        XCTAssertEqual(session.address, "http://away.lan")
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(PhotoBackup.shared.who, here)
        XCTAssertFalse(PhotoBackup.shared.isOn)
        XCTAssertTrue(PhotoBackup.Choices()[there].isOn)
        XCTAssertEqual(app.scans.all(of: there, signIn: nil).count, 1)

        let asks = await doubt { try await session.changeAddress(to: "third.lan") }
        XCTAssertNil(asks)
        XCTAssertEqual(session.address, "http://third.lan")
        XCTAssertFalse(PhotoBackup.shared.isOn)
        XCTAssertEqual(app.scans.all(of: here, signIn: nil).first?.asksFirst, true, "No address leads to it any more: it's nowhere else, and asks before it goes")
    }

    /// A no that was said by mistake, at the door or inside: the backup is off, and what waits isn't found. The page for the address says for
    /// which Nasby all of that is kept, and that it's this one can still be said there.
    func testANoSaidByMistakeCanBeTakenBack() async throws {
        let app = FakeApp(for: self), (session, here, there) = try await twice(in: app)
        XCTAssertEqual(session.keptForAnother.map(\.words), ["For the Nasby at away.lan the app keeps photo backup and what hasn't been sent yet."])
        XCTAssertEqual(session.keptForAnother.first?.question, "Is this the same Nasby as at away.lan?")
        try await session.changeAddress(to: "away.lan", despite: [.otherNAS, .signingOut])
        XCTAssertFalse(PhotoBackup.shared.isOn)
        // The address leads to this one now, and the scan, which is nowhere else, has come along
        XCTAssertEqual(session.keptForAnother.map(\.words), ["For another Nasby the app keeps photo backup."])
        session.join(with: try XCTUnwrap(session.keptForAnother.first))
        XCTAssertEqual(PhotoBackup.shared.who, here)
        XCTAssertTrue(PhotoBackup.shared.isOn)
        XCTAssertEqual(PhotoBackup.shared.folder, "Photos")
        XCTAssertEqual(PhotoBackup.Choices()[there], .init())
        let list = Self.support.appendingPathComponent(PhotoBackup.listName(nas: PhotoBackup.nas(of: here), folder: "Photos"))
        XCTAssertEqual(try String(contentsOf: list, encoding: .utf8), "photo-1\n", "What was sent isn't sent again")
        XCTAssertTrue(session.keptForAnother.isEmpty)

        // The session has ended, and at the door of a third address somebody says no
        FakeNAS.there.value["http://third.lan"] = .init(people: ["new": FakeNAS.owner], passwords: ["": "new"])
        session.ended()
        session.changeServer()
        XCTAssertTrue(session.keptForAnother.isEmpty, "Nobody is signed in")
        try await session.connect(to: "third.lan", despite: [.otherNAS])
        try await session.signIn(password: "harbor", name: nil, code: nil)
        XCTAssertFalse(PhotoBackup.shared.isOn)
        XCTAssertEqual(session.keptForAnother.map(\.address), ["away.lan"])
        session.join(with: try XCTUnwrap(session.keptForAnother.first))
        XCTAssertTrue(PhotoBackup.shared.isOn)
        let now = try XCTUnwrap(PhotoBackup.shared.who)
        XCTAssertNotEqual(now, here)
        XCTAssertEqual(app.scans.all(of: now, signIn: nil).count, 1)
        XCTAssertEqual(Set(["home", "away", "third"].map { session.nasID(for: URL(string: "http://\($0).lan")!) }), [PhotoBackup.nas(of: now)], "Each leads to it")
        PhotoBackup.shared.isOn = false
    }

    /// Whoever has the backup on at the NAS in use keeps it as it is.
    func testABackupThatIsOnHereStays() async throws {
        let app = FakeApp(for: self), (session, here, there) = try await twice(in: app)
        PhotoBackup.shared.isOn = true
        PhotoBackup.shared.folder = "Mine"
        try await session.changeAddress(to: "away.lan", despite: [.sameNAS])
        XCTAssertEqual(PhotoBackup.shared.folder, "Mine")
        XCTAssertTrue(PhotoBackup.shared.isOn)
        XCTAssertEqual(PhotoBackup.Choices()[there], .init())
        let list = Self.support.appendingPathComponent(PhotoBackup.listName(nas: PhotoBackup.nas(of: here), folder: "Photos"))
        XCTAssertEqual(try String(contentsOf: list, encoding: .utf8), "photo-1\n", "For when that folder is chosen again")
    }

    /// Nothing is kept for the NAS the app knew at the address: there's nothing to ask.
    func testNothingIsAskedWhereNothingIsKept() async throws {
        let nas = FakeNAS.NAS(people: ["abc": FakeNAS.owner]), app = FakeApp(for: self)
        FakeNAS.there.value = ["http://home.lan": nas, "http://away.lan": nas]
        app.defaults.set(["http://home.lan": UUID().uuidString, "http://away.lan": UUID().uuidString], forKey: Session.idsKey)
        let session = await app.opened()
        try await session.changeAddress(to: "away.lan")
        XCTAssertEqual(session.address, "http://away.lan")
        XCTAssertEqual(session.nasID(for: URL(string: "http://away.lan")!), session.nasID(for: URL(string: "http://home.lan")!))
    }

    /// The files kept on this iPhone go on the shelf of the NAS in use, each for whoever kept it.
    func testKeptFilesGoAlong() throws {
        let base = FileManager.default.temporaryDirectory.appendingPathComponent("entries-" + UUID().uuidString)
        addTeardownBlock { try? FileManager.default.removeItem(at: base) }
        func item(_ id: Int) throws -> Item {
            try NasbyClient.decoder.decode(Item.self, from: Data(#"{"id": \#(id), "path": "\#(id).pdf", "name": "\#(id).pdf", "ext": "pdf", "kind": "document", "size": 3}"#.utf8))
        }
        func shelve(_ files: [(id: Int, keeper: String, words: String)], on shelf: String) throws {
            let folder = base.appendingPathComponent(shelf)
            for file in files {
                let place = folder.appendingPathComponent("\(shelf)-\(file.id)")
                try FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
                try Data(file.words.utf8).write(to: place.appendingPathComponent("\(file.id).pdf"))
            }
            let kept = try files.map { Offline.Kept(item: try item($0.id), name: "\($0.id).pdf", keeper: $0.keeper, place: "\(shelf)-\($0.id)") }
            try JSONEncoder().encode(Offline.Shelf(who: "owner", signIn: Offline.mark("abc"), files: kept)).write(to: folder.appendingPathComponent("index.json"))
        }
        try shelve([(1, "owner", "here")], on: "one")
        try shelve([(1, "owner", "there"), (2, "owner", "there"), (3, "account kim", "there")], on: "other")
        let offline = Offline(base: base)
        offline.use(shelf: "one", oldName: "")
        offline.belong(to: try NasbyClient.decoder.decode(Me.self, from: Data(#"{"owner": true, "name": "Owner", "role": "owner"}"#.utf8)), by: "abc")
        XCTAssertEqual(offline.items.map(\.id), [1])

        offline.handOn(from: "other", to: "one")
        XCTAssertEqual(Set(offline.items.map(\.id)), [1, 2])
        XCTAssertEqual(offline.others.map(\.id), [3], "Kim's is still Kim's")
        XCTAssertEqual(try String(contentsOf: base.appendingPathComponent("one/one-1/1.pdf"), encoding: .utf8), "here", "The one that both had is the one from here")
        XCTAssertEqual(try String(contentsOf: base.appendingPathComponent("one/other-2/2.pdf"), encoding: .utf8), "there")
        XCTAssertFalse(offline.hasFiles(on: "other"))
        XCTAssertFalse(FileManager.default.fileExists(atPath: base.appendingPathComponent("other").path))

        // As it's read when the app is next opened
        let later = Offline(base: base)
        later.use(shelf: "one", oldName: "")
        XCTAssertEqual(later.others.count + later.items.count, 3)
    }

    /// What was picked and never arrived is said to the account at the NAS in use.
    func testWhatWasPickedGoesAlong() throws {
        let app = FakeApp(for: self)
        app.defaults.set(Data(#"{"other owner": {"lost": [{"count": 2, "names": ["a.pdf", "b.pdf"], "arePhotos": false}]}, "one account Kim": {"lost": []}}"#.utf8), forKey: "uploads.picked")
        let uploads = Uploads(scans: app.scans, defaults: app.defaults) { "one owner" }
        XCTAssertEqual(["one", "other"].map(uploads.hasNotes), [true, true])
        uploads.handOn(from: "other", to: "one")
        XCTAssertEqual(["one", "other"].map(uploads.hasNotes), [true, false])
        XCTAssertNotNil(uploads.parting(of: "one owner"))
        XCTAssertNil(uploads.parting(of: "other owner"))
    }
}
