import XCTest
@testable import Nasby

/// Signing in after a session has ended by itself. The place in the Files app is still there then, with what somebody
/// may have left in it to be sent.
@MainActor
final class SignInAgainTests: XCTestCase {
    /// Signed in as the owner until the session ended.
    private func ended(_ nas: FakeNAS.NAS = .init(people: ["abc": FakeNAS.owner, "new": FakeNAS.owner, "kim": FakeNAS.kim], passwords: ["": "new", "kim": "kim"]),
                       in app: FakeApp) async -> Session {
        FakeNAS.there.value = ["http://home.lan": nas, "http://away.lan": nas]
        let session = await app.opened()
        XCTAssertEqual(session.phase, .signedIn)
        app.files.somethingWaits = true
        session.ended()
        let gone = await app.timesGone()
        XCTAssertEqual(gone, 0, "Nobody has signed out")
        FakeNAS.asked.value = []
        return session
    }

    private func guest(_ work: () async throws -> Void) async -> Session.Guest? {
        do {
            try await work()
            return nil
        } catch {
            return error as? Session.Guest
        }
    }

    private func until(_ line: UInt = #line, _ isSo: () -> Bool) async {
        for _ in 0..<500 where !isSo() { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    func testSomebodyElseIsAskedBeforeWhatWaitsInFilesGoes() async {
        let app = FakeApp(for: self), session = await ended(in: app)
        let turnedAway = await guest { try await session.signIn(password: "harbor", name: "Kim", code: nil) }
        var gone = await app.timesGone()
        XCTAssertNotNil(turnedAway)
        XCTAssertEqual(gone, 0)
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertNil(session.client?.token, "Nobody is in yet")
        XCTAssertNil(app.keychain.get(Session.tokenKey))

        // No: the NAS is told, and nothing else comes of it
        if let turnedAway { session.turnAway(turnedAway) }
        await until { FakeNAS.asked.value.contains("POST http://home.lan/api/logout kim") }
        gone = await app.timesGone()
        XCTAssertEqual(gone, 0)
        XCTAssertEqual(session.phase, .signIn)

        // Yes
        let goesIn = await guest { try await session.signIn(password: "harbor", name: "Kim", code: nil) }
        if let goesIn { await session.goIn(goesIn) }
        gone = await app.timesGone()
        XCTAssertEqual(gone, 1)
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(session.config?.me.name, "Kim")
        XCTAssertEqual(app.keychain.get(Session.tokenKey), "kim")
        XCTAssertEqual(app.store.account?.token, "kim")
    }

    func testTheSameAccountAtTheSameAddressIsAskedNothing() async throws {
        let app = FakeApp(for: self), session = await ended(in: app)
        try await session.signIn(password: "harbor", name: nil, code: nil)
        let gone = await app.timesGone()
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(gone, 0)
        XCTAssertEqual(app.files.asked, 0)
        XCTAssertEqual(app.store.account?.token, "new", "What waits there goes with the new sign-in")
    }

    private static func mira(_ login: String) -> String {
        FakeNAS.person("Mira", login: login, level: "contributor", rights: [.add, .ask], folders: ["Photos", "House"])
    }

    /// This iPhone keeps a file for Mira, a signature, a scan that waits for the NAS, an option that the NAS hasn't heard of, and something in Files. Her
    /// photos are backed up to her private folder. Then whoever runs Nasby changes the name she signs in with, which that folder goes by too, and
    /// something else that ends her session.
    private func renamed(in app: FakeApp) async throws -> (session: Session, was: String, now: String) {
        let home = "http://home.lan", id = UUID().uuidString, names = ["mira", "mirabel"].map { "\(id) account \($0)" }
        let support = try XCTUnwrap(FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first)
        let shelf = support.appendingPathComponent("Offline/\(id)", isDirectory: true)
        addTeardownBlock { @MainActor in
            Uploads.shared.stop()
            for who in names {
                Uploads.shared.forget(who)
                PhotoBackup.Choices().forget(who)
                Scans().all(of: who, signIn: nil).forEach(Scans().remove)
                Keychain().set(nil, for: self.signature(who))
            }
            try? FileManager.default.removeItem(at: shelf)
        }
        app.defaults.set([home: id], forKey: Session.idsKey)
        let plan = #"{"id": 7, "path": "House/Plan.pdf", "name": "Plan.pdf", "ext": "pdf", "kind": "document", "size": 3}"#
        let kept = Offline.Kept(item: try NasbyClient.decoder.decode(Item.self, from: Data(plan.utf8)), name: "Plan.pdf", keeper: "account mira", place: "7-1")
        try FileManager.default.createDirectory(at: shelf, withIntermediateDirectories: true)
        try JSONEncoder().encode(Offline.Shelf(files: [kept])).write(to: shelf.appendingPathComponent("index.json"))
        PhotoBackup.Choices()[names[0]] = .init(isOn: true, folder: "Users/mira/Phone")
        Keychain().set("Mira's", for: signature(names[0]))

        // Her sign-in is called after the NAS here, so that each test has its own
        var nas = FakeNAS.NAS(people: [id: Self.mira("mira")], keys: ["on_new"], phonesInto: "Photos", options: #"{"ui.currency": "USD"}"#)
        FakeNAS.there.value = [home: nas]
        let session = await app.opened(with: id)
        XCTAssertEqual(app.store.sending?.whose, names[0])
        XCTAssertTrue(PhotoBackup.shared.isOn)
        XCTAssertEqual(Offline.shared.items.map(\.id), [7])
        FakeNAS.there.value = [:]
        session.choose(["ui.currency": .text("NOK")])
        await until { session.away }
        let paper = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).pdf")
        try Data("paper".utf8).write(to: paper)
        try Scans().keep(paper, as: .init(name: "Lease.pdf", folder: "Photos", who: names[0], signIn: Offline.mark(id)))
        app.files.somethingWaits = true
        session.ended()

        // Her key is on the NAS's list for her as before: that goes by the account, and not by what it's called
        nas.people = ["new": Self.mira("mirabel"), "kim": FakeNAS.person("Kim", level: "editor")]
        (nas.passwords, nas.phones, nas.takesFiles) = (["mirabel": "new", "kim": "kim"], [8], true)
        FakeNAS.there.value = [home: nas]
        (FakeNAS.asked.value, FakeNAS.took.value) = ([], [])
        return (session, names[0], names[1])
    }
    private func signature(_ who: String) -> String { "pdf.signature." + who.replacing(" ", with: ".", maxReplacements: 1) }

    /// The sign-in is another one, and so is the name. The key this iPhone sends with is still hers, and by that she's known again: nothing is asked, and all
    /// of it goes on for her under the new name.
    func testSomebodyWithAnotherNameIsKnownByTheKeyOfThisIPhone() async throws {
        let app = FakeApp(for: self), (session, was, now) = try await renamed(in: app)
        let asked = await guest { try await session.signIn(password: "harbor", name: "mirabel", code: nil) }
        XCTAssertNil(asked, "What waits in Files is hers")
        if let asked { await session.goIn(asked) }
        XCTAssertEqual(session.config?.me.login, "mirabel")
        XCTAssertEqual(PhotoBackup.shared.who, now)
        XCTAssertTrue(PhotoBackup.shared.isOn, "It was off, and nobody said so")
        XCTAssertEqual(PhotoBackup.shared.folder, "Users/mirabel/Phone")
        XCTAssertFalse(PhotoBackup.Choices()[was].isOn, "Nothing stays for whoever gets the old name")
        XCTAssertEqual(Offline.shared.items.map(\.id), [7])
        XCTAssertTrue(Offline.shared.others.isEmpty, "They'd be offered to be removed as somebody else's")
        XCTAssertEqual(session.kept("ui.currency"), .text("NOK"))
        XCTAssertEqual(Keychain().get(PdfTools.signatureKey(session)), "Mira's")
        // The scan was on this iPhone, and no page showed it
        await until { FakeNAS.took.value.count == 1 }
        XCTAssertTrue(FakeNAS.asked.value.contains { $0.hasPrefix("POST http://home.lan/api/fs/upload") && $0.hasSuffix(" new") })
        await until { FakeNAS.there.value["http://home.lan"]?.options == #"{"ui.currency":"NOK"}"# }
        let gone = await app.timesGone()
        XCTAssertEqual(gone, 0)
        XCTAssertEqual(app.store.account?.token, "new")
        XCTAssertEqual(app.store.account?.me, session.config?.me.powers)
        XCTAssertEqual(app.store.sending?.whose, now)
        // The next time she signs in with that name again, and it's known already
        session.ended()
        app.files.somethingWaits = true
        try await session.signIn(password: "harbor", name: "mirabel", code: nil)
        XCTAssertTrue(PhotoBackup.shared.isOn)
        XCTAssertEqual(PhotoBackup.shared.folder, "Users/mirabel/Phone")
        XCTAssertEqual(Offline.shared.items.map(\.id), [7])
    }

    /// Kim has another key. And where the NAS doesn't say whose this iPhone's is, or whether it's the one that made it, everything stays Mira's, and what waits
    /// in Files is asked about: two NASes can give the same number to two people's keys.
    func testNothingIsTakenAlongWithoutTheKey() async throws {
        let ways = [("kim", [9], []), ("mirabel", [], []), ("mirabel", [8], ["/api/phone"]), ("mirabel", [8], ["/api/send"])] as [(String, [Int], Set<String>)]
        for (name, keys, trouble) in ways {
            let app = FakeApp(for: self), (session, was, _) = try await renamed(in: app)
            FakeNAS.there.value["http://home.lan"]?.phones = keys
            FakeNAS.there.value["http://home.lan"]?.trouble = trouble
            let asked = await guest { try await session.signIn(password: "harbor", name: name, code: nil) }
            XCTAssertNotNil(asked, name)
            if let asked { await session.goIn(asked) }
            let gone = await app.timesGone()
            XCTAssertEqual(gone, 1)
            XCTAssertEqual(session.config?.me.login, name)
            XCTAssertFalse(PhotoBackup.shared.isOn)
            XCTAssertEqual(PhotoBackup.Choices()[was].folder, "Users/mira/Phone")
            XCTAssertTrue(Offline.shared.items.isEmpty)
            XCTAssertEqual(Offline.shared.others.map(\.id), [7])
            XCTAssertEqual(Scans().all(of: was, signIn: nil).map(\.name), ["Lease.pdf"])
            XCTAssertEqual(session.kept("ui.currency"), .text("USD"))
            XCTAssertNil(Keychain().get(PdfTools.signatureKey(session)))
            XCTAssertTrue(FakeNAS.took.value.isEmpty)
        }
    }

    /// She was in as the app heard of her new name. Her key goes by that as well then, and stays the same one: nothing of it is looked up under the old name later.
    func testTheKeyOfThisIPhoneGoesByANewNameToo() async throws {
        let app = FakeApp(for: self), home = "http://home.lan"
        FakeNAS.there.value = [home: .init(people: ["abc": Self.mira("mira")], keys: ["on_new"], phonesInto: "Photos")]
        let session = await app.opened()
        var key = try XCTUnwrap(app.store.sending)
        FakeNAS.asked.value = []
        FakeNAS.there.value[home]?.people["abc"] = Self.mira("mirabel")
        await session.refreshConfig()
        await session.setUpSending()
        key.whose = PhotoBackup.shared.who
        XCTAssertEqual(key.whose?.hasSuffix(" account mirabel"), true)
        XCTAssertEqual(app.store.sending, key)
        XCTAssertEqual(FakeNAS.asked.value.filter { $0.contains("/api/phone") }, [])
    }

    /// A NAS without switches is asked for nothing that it wasn't asked for before.
    func testAnOlderNASIsNotAskedForTheKeys() async throws {
        let kim = #"{"owner": false, "name": "Kimberly", "role": "editor"}"#, app = FakeApp(for: self)
        let session = await ended(.init(people: ["abc": FakeNAS.kim, "new": kim], passwords: ["kimberly": "new"], keys: ["on_new"], phonesInto: "Inbox", phones: [8]), in: app)
        app.files.somethingWaits = false
        try await session.signIn(password: "harbor", name: "Kimberly", code: nil)
        XCTAssertEqual(session.config?.me.name, "Kimberly")
        XCTAssertFalse(FakeNAS.asked.value.contains { $0.hasPrefix("GET http://home.lan/api/phone") })
    }

    /// What was added there is for the NAS it was added on, and this one was said to be another.
    func testTheSameAccountAtAnotherAddressIsAsked() async throws {
        let app = FakeApp(for: self), session = await ended(in: app)
        session.changeServer()
        try await session.connect(to: "away.lan", despite: [.otherNAS])
        var gone = await app.timesGone()
        XCTAssertEqual(gone, 0, "Only the address was typed")
        let asked = await guest { try await session.signIn(password: "harbor", name: nil, code: nil) }
        gone = await app.timesGone()
        XCTAssertNotNil(asked)
        XCTAssertEqual(gone, 0)

        // Back to where it was: that's nobody else
        session.changeServer()
        try await session.connect(to: "home.lan")
        try await session.signIn(password: "harbor", name: nil, code: nil)
        gone = await app.timesGone()
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(gone, 0)
    }

    func testNothingIsAskedWhenNothingWaits() async throws {
        let app = FakeApp(for: self), session = await ended(in: app)
        app.files.somethingWaits = false
        try await session.signIn(password: "harbor", name: "Kim", code: nil)
        XCTAssertEqual(app.files.asked, 1)
        XCTAssertEqual(session.config?.me.name, "Kim")
    }

    /// Whoever signs out has said yes to it already. The sign-in page comes while the place is on its way out, and iOS
    /// may take its time over that.
    func testNothingIsSaidOfAPlaceThatIsJustGoing() async {
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner])]
        let app = FakeApp(for: self), session = await app.opened()
        (app.files.somethingWaits, app.files.takes) = (true, .seconds(6))
        await session.signOut()
        let mayWait = await app.files.mayWaitForSomebody()
        XCTAssertFalse(mayWait)
        XCTAssertEqual(app.files.gone, 0)
    }

    /// A new iPhone, on which iOS doesn't answer in time.
    func testNothingIsSaidWhereNobodyWasSignedIn() async {
        let app = FakeApp(for: self)
        app.files.somethingWaits = true
        let mayWait = await app.files.mayWaitForSomebody()
        XCTAssertFalse(mayWait)
    }

    /// A code works once, so a yes goes in with the session that's there.
    func testAYesNeedsNoSecondCode() async {
        let app = FakeApp(for: self)
        let session = await ended(.init(people: ["abc": FakeNAS.owner, "kim": FakeNAS.kim], passwords: ["kim": "kim"], code: "123456"), in: app)
        let asked = await guest { try await session.signIn(password: "harbor", name: "Kim", code: "123456") }
        XCTAssertNotNil(asked)
        if let asked { await session.goIn(asked) }
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(FakeNAS.asked.value.count { $0 == "POST http://home.lan/api/login" }, 1)
    }

    /// The owner has signed in here with a name of their own, and left something in Files to be sent. From then on the NAS has trouble saying
    /// who it lets in.
    private func leftBySam(in app: FakeApp) async throws -> Session {
        let sam = FakeNAS.known(as: "Sam", login: "sam")
        let session = await ended(.init(people: ["abc": sam, "new": sam], passwords: ["sam": "new"]), in: app)
        app.files.somethingWaits = false
        try await session.signIn(password: "harbor", name: "sam", code: nil)
        await app.files.last?.value
        app.files.somethingWaits = true
        session.ended()
        FakeNAS.there.value["http://home.lan"]?.trouble = ["/api/config"]
        return session
    }

    /// A name says nothing about whose it is until the NAS has: also not one the owner had here. They're asked once more than they need be then, and
    /// a yes takes nothing of theirs away.
    func testTheOwnersOwnNameIsAskedAboutAndTakesNothingAway() async throws {
        let app = FakeApp(for: self), session = try await leftBySam(in: app)
        FakeNAS.there.value["http://home.lan"]?.people["newer"] = FakeNAS.known(as: "Sam", login: "sam")
        FakeNAS.there.value["http://home.lan"]?.passwords = ["sam": "newer"]
        let asked = await guest { try await session.signIn(password: "harbor", name: "Sam", code: nil) }
        XCTAssertNotNil(asked, "It isn't known yet that it's them")
        if let asked { await session.goIn(asked) }
        XCTAssertEqual(session.phase, .signedIn)
        FakeNAS.there.value["http://home.lan"]?.trouble = []
        await session.refreshConfig()
        await until { app.store.account?.token == "newer" }
        let gone = await app.timesGone()
        XCTAssertEqual(session.config?.me.key, "owner")
        XCTAssertEqual(gone, 0, "What waits there is theirs, and goes with the new sign-in")
    }

    /// The owner has another name by now, and somebody else the one they had. So it can be at two homes with a NAS at the same address, too.
    func testANameTheOwnerHadDoesNotTakeWhatTheyLeft() async throws {
        let app = FakeApp(for: self), session = try await leftBySam(in: app)
        FakeNAS.there.value["http://home.lan"]?.people["other"] = #"{"owner": false, "name": "Sam", "login": "sam", "role": "editor", "needs_profile": false}"#
        FakeNAS.there.value["http://home.lan"]?.passwords = ["sam": "other"]
        let asked = await guest { try await session.signIn(password: "harbor", name: "sam", code: nil) }
        XCTAssertNotNil(asked)
        // Whoever goes in unasked is known to the NAS a moment later
        FakeNAS.there.value["http://home.lan"]?.trouble = []
        await session.refreshConfig()
        await until { session.phase == .signIn || app.store.account?.token == "other" }
        let gone = await app.timesGone()
        XCTAssertEqual(gone, 0, "What the owner left went without a word")
    }

    /// The NAS lets somebody in and then doesn't say who that is: it goes by the name that was typed, as the NAS does.
    func testWhoItIsGoesByTheTypedNameWhileTheNASDoesNotSay() async throws {
        let nas = FakeNAS.NAS(people: ["abc": FakeNAS.owner], passwords: ["": "new", "owner": "new", "kim": "kim"])
        for (name, isAsked) in [(nil, false), ("", false), ("OWNER", false), ("kim", true)] as [(String?, Bool)] {
            let app = FakeApp(for: self), session = await ended(nas, in: app)
            FakeNAS.there.value["http://home.lan"]?.trouble = ["/api/config"]
            let asked = await guest { try await session.signIn(password: "harbor", name: name, code: nil) }
            XCTAssertEqual(asked != nil, isAsked, name ?? "without a name")
            XCTAssertEqual(session.phase, isAsked ? .signIn : .signedIn)
        }
    }

    /// A new password at the door lets its owner in. It isn't theirs what waits there, so they come by the sign-in, which asks.
    func testANewPasswordTakesNothingAwayEither() async throws {
        let app = FakeApp(for: self)
        let nas = FakeNAS.NAS(people: ["abc": FakeNAS.kim, "new": FakeNAS.owner], passwords: ["": "new"])
        let session = await ended(nas, in: app)
        try await session.resetPassword(code: "1234 5678", second: "", to: "harbor lantern low")
        let gone = await app.timesGone()
        XCTAssertEqual(gone, 0)
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertEqual(session.notice, "Your new password is set. Sign in with it.")
        XCTAssertNil(session.client?.token)
        await until { FakeNAS.asked.value.contains("POST http://home.lan/api/logout new") }      // that one is nobody's
    }

    /// Somebody goes to type another address while the new password's way in is still open: nobody has signed out.
    func testLeavingANewPasswordTakesNothingAwayEither() async throws {
        let app = FakeApp(for: self)
        let session = await ended(.init(people: ["abc": FakeNAS.kim, "new": FakeNAS.owner], passwords: ["": "new"], takes: 0.2), in: app)
        let reset = Task { try await session.resetPassword(code: "1234 5678", second: "", to: "harbor lantern low") }
        await until { FakeNAS.asked.value.contains("GET http://home.lan/api/config new") }
        session.changeServer()
        try await reset.value
        let gone = await app.timesGone()
        XCTAssertEqual(gone, 0)
        XCTAssertEqual(session.phase, .connect)
        XCTAssertNil(session.client?.token)
        await until { FakeNAS.asked.value.contains("POST http://home.lan/api/logout new") }
    }

    /// The NAS didn't say who it had let in, and does at its other address. That was asked about at the door.
    func testAYesHoldsAtAnotherAddressToo() async throws {
        let app = FakeApp(for: self), session = await ended(in: app)
        FakeNAS.there.value["http://home.lan"]?.trouble = ["/api/config"]
        let asked = await guest { try await session.signIn(password: "harbor", name: "Kim", code: nil) }
        await session.goIn(try XCTUnwrap(asked))
        XCTAssertNil(session.config)
        try await session.changeAddress(to: "away.lan")
        let gone = await app.timesGone()
        XCTAssertEqual(session.config?.me.name, "Kim")
        XCTAssertEqual(gone, 1)
    }

    /// The owner gave the account another name while it was signed in: it's nobody else, and its files go on waiting.
    func testARenamedAccountKeepsThePlace() async {
        let app = FakeApp(for: self), files = app.files, account = SharedStore.Account(address: URL(string: "http://home.lan")!, token: "abc")
        files.show(name: "home", for: "nas account Kim", with: account)
        files.show(name: "home", for: "nas account Kimberly", with: account)
        var gone = await app.timesGone()
        XCTAssertEqual(gone, 0)
        files.show(name: "home", for: "nas account Robin", with: .init(address: account.address, token: "def"))
        gone = await app.timesGone()
        XCTAssertEqual(gone, 1)
    }
}
