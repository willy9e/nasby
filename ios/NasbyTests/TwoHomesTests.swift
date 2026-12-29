import XCTest
@testable import Nasby

/// Two homes whose Nasby is at the same address, and an iPhone that goes from one to the other.
@MainActor
final class TwoHomesTests: XCTestCase {
    private static let home = URL(string: "http://home.lan")!

    private func doubt(_ work: () async throws -> Void) async -> Session.Doubt? {
        do {
            try await work()
            return nil
        } catch {
            return error as? Session.Doubt
        }
    }

    /// The NAS at home, which has given this iPhone a key to send with, and the one in the other home. Each has its own owner.
    private static let atHome = FakeNAS.NAS(people: ["abc": FakeNAS.owner, "new": FakeNAS.owner], passwords: ["": "new"], keys: ["on_home"])
    private static let elsewhere = FakeNAS.NAS(people: ["two": FakeNAS.owner], passwords: ["": "two"])

    /// An app that's signed in at home, with its photo backup on, a scan that waits, and the key it sends with.
    private func keeping(in app: FakeApp) async throws -> (session: Session, who: String) {
        FakeNAS.there.value = ["http://home.lan": Self.atHome]
        let session = await app.opened(), who = try XCTUnwrap(PhotoBackup.shared.who)
        addTeardownBlock { @MainActor in PhotoBackup.Choices()[who] = .init() }
        PhotoBackup.shared.isOn = true
        try app.scan(for: who)
        app.store.sending = .init(address: Self.home, key: "on_home", keyID: 1, folder: "Inbox", whose: who)
        return (session, who)
    }

    /// The iPhone is taken to where this Nasby answers at the address. It doesn't know the sign-in, which the first page to ask finds out.
    private func goes(_ session: Session, to nas: FakeNAS.NAS) {
        FakeNAS.there.value = ["http://home.lan": nas]
        session.ended("You were signed out. Sign in again.")
        XCTAssertEqual(session.phase, .signIn)
    }

    private func signIn(to session: Session) async throws { try await session.signIn(password: "harbor", name: nil, code: nil) }

    /// The photos and the scan are for the NAS at home. The one in the other home got them, as soon as its owner signed in.
    func testAnotherNasbyAtTheSameAddressIsAskedAbout() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        goes(session, to: Self.elsewhere)
        let asks = await doubt { try await signIn(to: session) }
        XCTAssertEqual(asks?.about, .sameNAS)
        XCTAssertEqual(asks?.title, "Is this the same Nasby as before?")
        XCTAssertEqual(asks?.words, "This one doesn't know this \(ThisDevice.name). If it's the same one, the app carries on with photo backup and what hasn't been sent yet. "
                       + "If it's another one, nothing is taken along, and all of that waits on this \(ThisDevice.name) for the first one.")
        XCTAssertEqual(session.phase, .signIn, "Nobody has gone in")
        XCTAssertNotEqual(PhotoBackup.shared.who, who, "Nothing goes on for the account at home")
        XCTAssertFalse(FakeNAS.asked.value.contains { $0.hasPrefix("POST http://home.lan/api/login") }, "The password hasn't gone anywhere")
        XCTAssertEqual(app.store.sending?.key, "on_home", "Nothing has changed")
    }

    /// It's another one: it gets nothing of the first one's. Back home, all of that is there again, and nothing is asked.
    func testWhatIsKeptWaitsForTheFirstOne() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        goes(session, to: Self.elsewhere)
        try await session.signIn(password: "harbor", name: nil, code: nil, despite: [.otherNAS, .signingOut])
        XCTAssertEqual(session.phase, .signedIn)
        let there = try XCTUnwrap(PhotoBackup.shared.who)
        XCTAssertNotEqual(there, who)
        XCTAssertFalse(PhotoBackup.shared.isOn)
        XCTAssertTrue(app.scans.all(of: there, signIn: nil).isEmpty)
        XCTAssertNil(app.store.sending, "The key from home sends nothing here, and isn't taken for one of this NAS's")
        // The other home's NAS gives the iPhone a key of its own, and the app is told to back up there as well
        var other = Self.elsewhere
        other.keys = ["on_there"]
        app.store.sending = .init(address: Self.home, key: "on_there", keyID: 1, folder: "Inbox", whose: there)
        addTeardownBlock { @MainActor in PhotoBackup.Choices()[there] = .init() }
        PhotoBackup.shared.isOn = true

        for (nas, account, key) in [(Self.atHome, who, "on_home"), (other, there, "on_there"), (Self.atHome, who, "on_home")] {
            goes(session, to: nas)
            let asks = await doubt { try await signIn(to: session) }
            XCTAssertNil(asks, "Each is known by its key")
            XCTAssertEqual(session.phase, .signedIn)
            XCTAssertEqual(PhotoBackup.shared.who, account)
            XCTAssertTrue(PhotoBackup.shared.isOn)
            XCTAssertEqual(app.scans.all(of: account, signIn: nil).count, account == who ? 1 : 0)
            XCTAssertEqual(app.store.sending?.key, key)
            XCTAssertEqual(app.store.sending?.whose, account)
        }
    }

    /// At the sign-in screen in the other home, the person goes to the address page and types the address there, which is the same
    /// one. That's asked about as well. Back home, that way too, all of it is there again, and nothing is asked.
    func testTheAddressPageIsNoWayRoundTheQuestion() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        goes(session, to: Self.elsewhere)
        session.changeServer()
        XCTAssertNil(app.store.sending, "Nothing is shared to a NAS that somebody has gone away from")
        try await session.connect(to: "home.lan")
        let asks = await doubt { try await signIn(to: session) }
        XCTAssertEqual(asks?.about, .sameNAS)
        XCTAssertEqual(session.phase, .signIn, "Nobody has gone in")
        XCTAssertFalse(FakeNAS.asked.value.contains { $0.hasPrefix("POST http://home.lan/api/login") }, "The password hasn't gone anywhere")
        try await session.signIn(password: "harbor", name: nil, code: nil, despite: [.otherNAS, .signingOut])
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertNotEqual(PhotoBackup.shared.who, who)
        XCTAssertFalse(PhotoBackup.shared.isOn)

        goes(session, to: Self.atHome)
        session.changeServer()
        try await session.connect(to: "home.lan")
        let asksAgain = await doubt { try await signIn(to: session) }
        XCTAssertNil(asksAgain, "It's known by its key")
        XCTAssertEqual(PhotoBackup.shared.who, who)
        XCTAssertTrue(PhotoBackup.shared.isOn)
        XCTAssertEqual(app.scans.all(of: who, signIn: nil).count, 1)
        XCTAssertEqual(app.store.sending?.key, "on_home")
    }

    /// The same at home, where the key was turned off: after a yes that key isn't gone by any more.
    func testAYesAfterTheAddressPageIsSaidOnce() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        var home = Self.atHome
        (home.people, home.keys) = (["new": FakeNAS.owner], [])
        goes(session, to: home)
        session.changeServer()
        try await session.connect(to: "home.lan")
        let asks = await doubt { try await signIn(to: session) }
        XCTAssertEqual(asks?.about, .sameNAS)
        try await session.signIn(password: "harbor", name: nil, code: nil, despite: [.sameNAS])
        XCTAssertEqual(PhotoBackup.shared.who, who)
        XCTAssertTrue(PhotoBackup.shared.isOn)
        goes(session, to: home)
        let asksAgain = await doubt { try await signIn(to: session) }
        XCTAssertNil(asksAgain)
        XCTAssertEqual(PhotoBackup.shared.who, who)
    }

    /// The session ended at home, as sessions do: nothing is asked there.
    func testTheSameNasbyIsNotAskedAbout() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        var home = Self.atHome
        home.people = ["new": FakeNAS.owner]
        goes(session, to: home)
        try await signIn(to: session)
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(PhotoBackup.shared.who, who)
        XCTAssertTrue(PhotoBackup.shared.isOn)
        XCTAssertEqual(app.store.sending?.key, "on_home")
    }

    /// Somebody turned the iPhone's key off on the NAS, and the session ended. That's asked about, and a yes carries on.
    func testAKeyThatWasTurnedOffIsAskedAbout() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        var home = Self.atHome
        (home.people, home.keys) = (["new": FakeNAS.owner], [])
        goes(session, to: home)
        let asks = await doubt { try await signIn(to: session) }
        XCTAssertEqual(asks?.about, .sameNAS)
        try await session.signIn(password: "harbor", name: nil, code: nil, despite: [.sameNAS])
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(PhotoBackup.shared.who, who)
        XCTAssertTrue(PhotoBackup.shared.isOn)
        XCTAssertEqual(app.scans.all(of: who, signIn: nil).count, 1)
        XCTAssertNil(app.store.sending, "It's of no use there any more, and another is made")
    }

    /// The same, and somebody says no by mistake. That can be put right inside, although both are at one address.
    func testANoSaidByMistakeCanBeTakenBack() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        var home = Self.atHome
        (home.people, home.keys) = (["new": FakeNAS.owner], [])
        goes(session, to: home)
        try await session.signIn(password: "harbor", name: nil, code: nil, despite: [.otherNAS, .signingOut])
        let now = try XCTUnwrap(PhotoBackup.shared.who)
        addTeardownBlock { @MainActor in PhotoBackup.Choices()[now] = .init() }
        XCTAssertNotEqual(now, who)
        XCTAssertFalse(PhotoBackup.shared.isOn)
        XCTAssertEqual(session.keptForAnother.map(\.words), ["For another Nasby the app keeps photo backup and what hasn't been sent yet."])
        session.join(with: try XCTUnwrap(session.keptForAnother.first))
        XCTAssertTrue(PhotoBackup.shared.isOn)
        XCTAssertEqual(app.scans.all(of: now, signIn: nil).map(\.asksFirst), [nil])
        XCTAssertTrue(session.keptForAnother.isEmpty)
    }

    /// Nothing would go to the other one, so there's nothing to ask. It's another NAS to the app all the same.
    func testNothingIsAskedWhereNothingIsKept() async throws {
        FakeNAS.there.value = ["http://home.lan": Self.atHome]
        let app = FakeApp(for: self), session = await app.opened(), who = try XCTUnwrap(PhotoBackup.shared.who)
        app.store.sending = .init(address: Self.home, key: "on_home", keyID: 1, folder: "Inbox", whose: who)
        goes(session, to: Self.elsewhere)
        try await signIn(to: session)
        XCTAssertEqual(session.phase, .signedIn)
        let there = try XCTUnwrap(PhotoBackup.shared.who)
        XCTAssertNotEqual(there, who)
        XCTAssertNil(app.store.sending)
    }

    /// A NAS that says neither yes nor no to the key is the one the app knows at the address, as every NAS was before.
    func testWithoutAnAnswerNothingIsAsked() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        var home = Self.atHome
        (home.people, home.trouble) = (["new": FakeNAS.owner], ["/api/send"])
        goes(session, to: home)
        try await signIn(to: session)
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(PhotoBackup.shared.who, who)
        XCTAssertEqual(app.store.sending?.key, "on_home")
    }

    /// A new password set at the door signs in by itself. Not at a Nasby that's asked about: the sign-in card does the asking.
    func testAPasswordSetAtTheDoorDoesntLetInAtAnotherNasby() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        goes(session, to: Self.elsewhere)
        try await session.resetPassword(code: "123456", second: "", to: "harbor")
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertEqual(session.notice, "Your new password is set. Sign in with it.")
        XCTAssertNotEqual(PhotoBackup.shared.who, who)
        let asks = await doubt { try await signIn(to: session) }
        XCTAssertEqual(asks?.about, .sameNAS)
    }

    /// Nor where a password was mistyped at home before, which had been found to be the NAS the app knows.
    func testAMistypedPasswordAtHomeSaysNothingOfTheOtherNasby() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        var home = Self.atHome
        home.passwords = [:]
        goes(session, to: home)
        do {
            try await signIn(to: session)
            XCTFail("The password is wrong")
        } catch {}
        FakeNAS.there.value = ["http://home.lan": Self.elsewhere]
        try await session.resetPassword(code: "123456", second: "", to: "harbor")
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertNotEqual(PhotoBackup.shared.who, who)
    }
}
