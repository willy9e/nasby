import SwiftUI
import XCTest
@testable import Nasby

/// An address without https, at a NAS that sends on to https: its Tailscale add-on does, and many a proxy.
@MainActor
final class SentOnTests: XCTestCase {
    private let http = URL(string: "http://nas.example.com")!, https = URL(string: "https://nas.example.com")!

    private func nas(people: [String: String] = ["abc": FakeNAS.owner, "new": FakeNAS.owner]) {
        FakeNAS.there.value = ["http://nas.example.com": .init(sendsOn: "https://nas.example.com"),
                               "https://nas.example.com": .init(people: people, passwords: ["": "new"]),
                               "http://home.lan": .init(people: people, passwords: ["": "new"])]
    }

    private func until(_ line: UInt = #line, _ isSo: () -> Bool) async {
        for _ in 0..<500 where !isSo() { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    func testOnlyHTTPSOnTheSameHostIsGoneOnWith() throws {
        func goesOn(_ from: String, _ to: String) throws -> String {
            NasbyClient.goesOn(from: try XCTUnwrap(URL(string: from)), to: URL(string: to)).absoluteString
        }
        XCTAssertEqual(try goesOn("http://nas.ts.net", "https://nas.ts.net/api/health"), "https://nas.ts.net")
        XCTAssertEqual(try goesOn("http://NAS.ts.net:8484", "https://nas.ts.net/api/health"), "https://NAS.ts.net")
        XCTAssertEqual(try goesOn("http://nas.ts.net:8484", "https://nas.ts.net:8443/api/health"), "https://nas.ts.net:8443")
        XCTAssertEqual(try goesOn("http://[fd7a::1]", "https://[fd7a::1]/api/health"), "https://[fd7a::1]")
        for (from, to) in [("http://nas.lan", "http://nas.lan/api/health"), ("http://nas.lan", "https://other.lan/api/health"),
                           ("http://nas.lan", "https://my.nas.lan/api/health"), ("http://nas.lan", "http://nas.lan:81/api/health"),
                           ("http://nas.lan", "https://nas.lan/welcome"), ("https://nas.lan", "http://nas.lan/api/health"),
                           ("https://nas.lan", "https://nas.lan:8443/api/health")] {
            XCTAssertEqual(try goesOn(from, to), from, to)
        }
        XCTAssertEqual(NasbyClient.goesOn(from: http, to: nil), http)
    }

    func testTheFirstPageGoesOnWithHTTPS() async throws {
        nas()
        let app = FakeApp(for: self), session = await app.opened(at: nil, with: nil)
        XCTAssertEqual(session.phase, .connect)
        try await session.connect(to: "nas.example.com")
        XCTAssertEqual(session.address, "https://nas.example.com")
        XCTAssertFalse(session.warnsAboutHTTP)
        XCTAssertEqual(app.defaults.string(forKey: Session.addressKey), "https://nas.example.com")
        try await session.signIn(password: "harbor", name: nil, code: nil)
        XCTAssertEqual(session.phase, .signedIn)
        await app.files.last?.value
        XCTAssertEqual(app.store.account?.address, https)
    }

    /// It was used without https before, and is typed in again.
    func testTheFirstPageKnowsTheNASByEitherAddress() async throws {
        nas()
        let app = FakeApp(for: self), session = await app.opened(at: nil, with: nil)
        let mine = session.nasID(for: http)
        try await session.connect(to: "nas.example.com")
        XCTAssertEqual(session.nasID(for: https), mine)
        // One that https has already is what everything there is kept by. What was scanned by the other goes along
        let before = URL(string: "http://home.lan")!, after = URL(string: "https://home.lan")!
        let other = session.nasID(for: before), known = session.nasID(for: after)
        try app.scan(for: "\(other) owner")
        FakeNAS.there.value[before.absoluteString]?.sendsOn = after.absoluteString
        FakeNAS.there.value[after.absoluteString] = .init()
        try await session.connect(to: "home.lan")
        XCTAssertEqual(session.nasID(for: after), known)
        XCTAssertEqual(session.nasID(for: before), known)
        XCTAssertEqual(app.scans.all(of: "\(known) owner", signIn: nil).count, 1)
    }

    func testAChangeOfAddressGoesOnWithHTTPS() async throws {
        nas()
        let app = FakeApp(for: self), session = await app.opened(), home = URL(string: "http://home.lan")!
        let mine = session.nasID(for: home)
        app.store.sending = .init(address: home, key: "key", keyID: 7, folder: "Inbox", whose: "\(mine) owner")
        // Without a word about an address that isn't encrypted
        try await session.changeAddress(to: "nas.example.com")
        await app.files.last?.value
        XCTAssertEqual(session.address, "https://nas.example.com")
        XCTAssertEqual(app.defaults.string(forKey: Session.addressKey), "https://nas.example.com")
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(session.nasID(for: https), mine)
        XCTAssertEqual(app.store.account?.address, https)
        XCTAssertEqual(app.store.sending?.address, https)
        XCTAssertEqual(app.files.gone, 0)
    }

    func testAnAddressSavedEarlierBecomesHTTPS() async throws {
        nas()
        let app = FakeApp(for: self), mine = UUID().uuidString
        app.defaults.set([http.absoluteString: mine], forKey: Session.idsKey)
        app.store.sending = .init(address: http, key: "key", keyID: 7, folder: "Inbox", whose: "\(mine) owner")
        let session = await app.opened(at: http.absoluteString)
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(session.address, "https://nas.example.com")
        XCTAssertEqual(app.defaults.string(forKey: Session.addressKey), "https://nas.example.com")
        XCTAssertEqual(session.nasID(for: https), mine)
        let owner = Me(name: "", role: "owner", owner: true, folders: [], level: "owner", rights: Right.allCases.map(\.rawValue), admin: true)
        XCTAssertEqual(app.store.account, .init(address: https, token: "abc", me: owner))
        XCTAssertEqual(app.store.sending, .init(address: https, key: "key", keyID: 7, folder: "Inbox", whose: "\(mine) owner"))
        XCTAssertEqual(app.keychain.get(Session.tokenKey), "abc")
    }

    /// The session had ended when the app was closed: whoever signs in again comes back to what they had.
    func testTheSignInPageGoesOnWithHTTPS() async throws {
        nas()
        let app = FakeApp(for: self), mine = UUID().uuidString
        app.defaults.set([http.absoluteString: mine], forKey: Session.idsKey)
        app.files.show(name: "nas", for: "\(mine) owner", with: .init(address: http, token: "old"))
        app.files.lock()
        app.files.somethingWaits = true
        let session = await app.opened(at: http.absoluteString, with: nil)
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertFalse(session.warnsAboutHTTP, "Not even for a moment")
        try await session.signIn(password: "harbor", name: nil, code: nil)
        let gone = await app.timesGone()
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(session.nasID(for: https), mine)
        XCTAssertEqual(gone, 0)
        XCTAssertEqual(app.store.account?.address, https)
    }

    /// Nobody is signed in, so there's nobody to offer anything to while the saved address is tried.
    func testOnlyAWheelShowsWhileASavedAddressIsTried() async throws {
        nas()
        FakeNAS.there.value[http.absoluteString]?.takes = 1
        let session = FakeApp(for: self).closed(at: http.absoluteString, with: nil)
        let window = try show(UIHostingController(rootView: RootView().environment(session)))
        // The pages with something to do on them scroll
        func scrolls(_ view: UIView) -> Bool { view is UIScrollView || view.subviews.contains(where: scrolls) }
        let start = Task { await session.start() }
        await until { !FakeNAS.asked.value.isEmpty }
        try await Task.sleep(for: .milliseconds(100))
        XCTAssertEqual(session.phase, .starting)
        XCTAssertFalse(scrolls(window))
        await start.value
        XCTAssertEqual(session.phase, .signIn)
        await until { scrolls(window) }
    }

    /// The NAS is back just then, and has begun to send on to https since it was last there.
    func testSigningOutIsSaidWhereItSendsOnTo() async {
        FakeNAS.there.value = [:]
        let app = FakeApp(for: self), session = await app.opened(at: http.absoluteString)
        XCTAssertEqual(session.phase, .unreachable)
        app.store.sending = .init(address: http, key: "key", keyID: 7, folder: "Inbox", whose: "nas owner")
        nas()
        await session.signOut()
        await until { FakeNAS.asked.value.contains("POST https://nas.example.com/api/logout abc") }
        XCTAssertTrue(FakeNAS.asked.value.contains("DELETE https://nas.example.com/api/phone/7 abc"))
    }

    /// The Tailscale add-on's own address, which isn't warned about.
    func testTheDoorGoesOnWithHTTPSByItself() async throws {
        let door = "http://nas.tail1234.ts.net", behind = "https://nas.tail1234.ts.net"
        FakeNAS.there.value = [door: .init(sendsOn: behind), behind: .init(people: ["new": FakeNAS.owner], passwords: ["": "new"])]
        for ask in [{ await $0.refreshAuth() }, { _ = try? await $0.askForResetCode() }] as [(Session) async -> Void] {
            let app = FakeApp(for: self), session = await app.opened(at: door, with: nil)
            XCTAssertEqual(session.address, door)
            await ask(session)
            XCTAssertEqual(session.address, behind)
            XCTAssertEqual(app.defaults.string(forKey: Session.addressKey), behind)
        }
        // A new password goes there too, and leads in
        let app = FakeApp(for: self), session = await app.opened(at: door, with: nil)
        try await session.resetPassword(code: "1234 5678", second: "", to: "harbor lantern low")
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(session.address, behind)
        XCTAssertNil(session.notice)
    }

    /// Whether it's there and who is signed in are two questions, with one time for both.
    func testLookingForTheNASTakesNoLongerThanItMay() async {
        let app = FakeApp(for: self)
        FakeNAS.there.value = [:]
        let session = await app.opened()
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner], takes: 0.4)]
        await session.check(within: 0.6)
        XCTAssertEqual(session.phase, .unreachable)
        await session.check(within: 5)
        XCTAssertEqual(session.phase, .signedIn)
    }

    /// Several pages look for the NAS at once: it's moved for all of them, and once.
    func testPagesThatLookAtTheSameTime() async {
        let app = FakeApp(for: self)
        FakeNAS.there.value = [:]
        let session = await app.opened(at: http.absoluteString)
        session.carryOn()
        nas()
        async let one = session.isBack(), two = session.isBack(), three = session.isBack()
        let all = await [one, two, three]
        XCTAssertEqual(all, [true, true, true])
        XCTAssertEqual(session.address, "https://nas.example.com")
        XCTAssertEqual(session.config?.me.owner, true)
    }

    /// Opened while the NAS was away. Once it's back the pages go on with the client they have.
    func testTheAddressIsKeptWhenTheNASIsBack() async {
        let app = FakeApp(for: self)
        FakeNAS.there.value = [:]
        let session = await app.opened(at: http.absoluteString)
        XCTAssertEqual(session.phase, .unreachable)
        XCTAssertTrue(session.warnsAboutHTTP)
        session.carryOn()
        let had = session.client
        nas()
        let seen = expectation(description: "The pages that show the address hear of it")
        withObservationTracking { _ = session.warnsAboutHTTP } onChange: { seen.fulfill() }
        let isBack = await session.isBack()
        XCTAssertTrue(isBack)
        await fulfillment(of: [seen], timeout: 2)
        XCTAssertEqual(session.address, "https://nas.example.com")
        XCTAssertFalse(session.warnsAboutHTTP)
        XCTAssertTrue(session.client === had)
        XCTAssertEqual(session.config?.me.owner, true)
        await app.files.last?.value
        XCTAssertEqual(app.store.account?.address, https)
    }

    func testAnotherHostIsLeftAsItIs() async throws {
        FakeNAS.there.value = ["http://nas.lan": .init(sendsOn: "https://home.lan"), "https://home.lan": .init(people: ["abc": FakeNAS.owner])]
        let app = FakeApp(for: self), session = await app.opened(at: nil, with: nil)
        try await session.connect(to: "nas.lan")
        XCTAssertEqual(session.address, "http://nas.lan")
    }
}
