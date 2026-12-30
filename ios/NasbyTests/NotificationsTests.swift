import SwiftUI
import UserNotifications
import XCTest
@testable import Nasby

/// Notifications on this iPhone: what arrives, where a tap leads, who has the row in Settings, and what the NAS is told.
@MainActor
final class NotificationsTests: XCTestCase {
    /// A NAS that writes down what it's asked. `down` are calls that get no answer.
    private final class Told: URLProtocol {
        static let asked = Locked<[String]>([])
        static let bodies = Locked<[String]>([])
        static let config = Locked("")
        static let down = Locked<Set<String>>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let name = "\(request.httpMethod ?? "GET") \(url.path)"
            Self.asked.value.append(name)
            if let stream = request.httpBodyStream {
                stream.open()
                var data = Data(), bytes = [UInt8](repeating: 0, count: 4096)
                while stream.hasBytesAvailable {
                    let n = stream.read(&bytes, maxLength: bytes.count)
                    if n <= 0 { break }
                    data.append(contentsOf: bytes[0..<n])
                }
                if name == "POST /api/push" { Self.bodies.value.append(String(decoding: data, as: UTF8.self)) }
            }
            if Self.down.value.contains(name) { return client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost)) ?? () }
            let text = switch name {
            case "GET /api/config": Self.config.value
            case "GET /api/health": #"{"ok": true, "version": "0.43.0"}"#
            case "POST /api/push": #"{"id": \#(Self.bodies.value.count)}"#
            default: #"{"ok": true}"#
            }
            guard let http = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(text.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    /// What iOS was asked for.
    private final class IOS {
        var status = UNAuthorizationStatus.notDetermined
        var asks = 0, registers = 0, unregisters = 0, clears = 0
    }

    private let ios = IOS()
    private let suite = "NotificationsTests"
    private var defaults: UserDefaults!
    private var keychain: Keychain { Push.keychain(service: suite) }

    override func setUp() async throws {
        defaults = UserDefaults(suiteName: suite)
        defaults.removePersistentDomain(forName: suite)
        Push.forgetKey(in: keychain)
        Told.asked.value = []
        Told.bodies.value = []
        Told.down.value = []
    }

    override func tearDown() async throws {
        Push.forgetKey(in: keychain)
        defaults.removePersistentDomain(forName: suite)
    }

    private func pushes() -> Pushes {
        var system = Pushes.System()
        system.status = { [ios] in ios.status }
        system.ask = { [ios] in
            ios.asks += 1
            ios.status = .authorized
        }
        system.register = { [ios] in ios.registers += 1 }
        system.unregister = { [ios] in ios.unregisters += 1 }
        system.clear = { [ios] in ios.clears += 1 }
        return Pushes(defaults: defaults, keychain: keychain, system: system)
    }

    private func json(push: Bool, me: String = #"{"owner": true, "name": "Owner", "role": "owner"}"#) -> String {
        #"{"version": "0.43.0", "me": \#(me), "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []\#(push ? #", "push": true"# : "")}"#
    }

    private func config(push: Bool, me: String = #"{"owner": true, "name": "Owner", "role": "owner"}"#) throws -> ServerConfig {
        try NasbyClient.decode(Data(json(push: push, me: me).utf8))
    }

    private func session(push: Bool, _ pushes: Pushes) async -> Session {
        Told.config.value = json(push: push)
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        let client = NasbyClient(base: URL(string: "http://pushes.test:8484")!, token: "abc", session: URLSession(configuration: setup))
        let session = Session(signedInTo: client, defaults: defaults, pushes: pushes)
        await session.refreshConfig()
        return session
    }

    private var toPush: [String] { Told.asked.value.filter { $0.contains("/api/push") } }

    // ---------------------------------------------------------------- what arrives

    // Made with the server's scheme (Python's AESGCM): the key is bytes 0 to 31, the nonce bytes 100 to 111
    private let key = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
    private let sealed = "ZGVmZ2hpamtsbW5vMzmqDw2FM7wEQn2quwYBiDLiaXzuHpcHwvOAaNnByizty3rgbkbzYd2fGUyJYqiueDDtlwA9IFvayIyyjvjWqmnrtC40y6glwKxRIHnvE8pEWm9V062v/P/TFesIZy8l+wKwUktv3QjWlKrnmC2aikNI62qxW8QVLSACYfNIXxbP6yDkujGs"

    func testWhatTheNASSendsIsRead() {
        keychain.set(key, for: "push.key")
        XCTAssertEqual(Push.open(sealed, in: keychain), Push.Alert(title: "Backup overdue", body: "The last backup was 9 days ago – Küche", path: "#/status", event: "backup"))
    }

    func testWhatWasChangedOrIsForAnotherKeyIsNot() throws {
        keychain.set(key, for: "push.key")
        var bytes = try XCTUnwrap(Data(base64Encoded: sealed))
        bytes[20] ^= 1
        XCTAssertNil(Push.open(bytes.base64EncodedString(), in: keychain))
        for bad in ["", "not base64 !", "AAAA"] { XCTAssertNil(Push.open(bad, in: keychain), bad) }
        keychain.set(Data(repeating: 7, count: 32).base64EncodedString(), for: "push.key")
        XCTAssertNil(Push.open(sealed, in: keychain))
        Push.forgetKey(in: keychain)
        XCTAssertNil(Push.open(sealed, in: keychain))
    }

    func testTheKeyIsMadeOnceAndIs32Bytes() {
        let made = Push.key(in: keychain)
        XCTAssertEqual(Data(base64Encoded: made)?.count, 32)
        XCTAssertEqual(Push.key(in: keychain), made)
        Push.forgetKey(in: keychain)
        XCTAssertNotEqual(Push.key(in: keychain), made)
    }

    // ---------------------------------------------------------------- where a tap leads

    func testATappedPathLeadsToItsPage() {
        XCTAssertEqual(Route.from(path: "#/settings/security"), .setting("security"))
        XCTAssertEqual(Route.from(path: "#/search?open=12"), .item(12))
        XCTAssertEqual(Route.from(path: "#/status"), .web(route: "status", title: "Status"))
        XCTAssertEqual(Route.from(path: "#/search?q=roof"), .web(route: "search?q=roof", title: "Search"))
    }

    /// As the NAS quotes a folder's name: "~" stays as it is, accents become three times as long, up to 1000 bytes in all.
    func testALongOrTildedFolderIsLedTo() {
        for route in ["browse/~old/Caf%C3%A9", "browse/" + String(repeating: "%C3%A9", count: 160), "browse/" + String(repeating: "a", count: 991)] {
            XCTAssertEqual(Route.from(path: "#/" + route), .web(route: route, title: "Browse"), route)
        }
        XCTAssertNil(Route.from(path: "#/browse/" + String(repeating: "a", count: 992)))
    }

    /// Another account's sign-in alert names Security, which only whoever runs Nasby has.
    func testASignInAlertLeadsAnEditorToTheirOwnSignIns() throws {
        guard case .setting(let name) = Route.from(path: "#/settings/security") else { return XCTFail("It's a page of Settings") }
        let editor = try config(push: true, me: #"{"owner": false, "name": "Ed", "role": "editor"}"#)
        XCTAssertEqual(SettingPageView.way(name, for: editor.me), .me)
        XCTAssertEqual(SettingPageView.way(name, for: try config(push: true).me), .security)
        let admin = try config(push: true, me: #"{"owner": false, "name": "Al", "role": "editor", "admin": true}"#)
        XCTAssertEqual(SettingPageView.way(name, for: admin.me), .security)
    }

    func testTheAlertsSayWhereTheyGo() throws {
        func words(_ me: String, sends: Bool) throws -> (note: String, labels: [String]) {
            let part = try XCTUnwrap(NotificationsView.alerts(for: try config(push: sends, me: me).me, sendsToDevices: sends))
            return (part.blocks[0].note, part.blocks[0].fields.map(\.label))
        }
        let owner = #"{"owner": true, "name": "Owner", "role": "owner"}"#
        let admin = #"{"owner": false, "name": "Al", "role": "editor", "admin": true, "rights": []}"#
        XCTAssertTrue(try words(owner, sends: true).note.hasPrefix("Alerts go to your browsers and phones that have notifications on"))
        XCTAssertTrue(try words(owner, sends: true).labels.contains("Another service for alerts"))
        XCTAssertTrue(try words(owner, sends: false).note.hasPrefix("Get alerts on your phone"))
        XCTAssertTrue(try words(admin, sends: true).note.hasPrefix("Alerts go to the owner's browsers"))
        // The relay is the owner's to set, on a NAS that sends to phones
        func relay(_ me: String, sends: Bool) throws -> Bool {
            let part = try XCTUnwrap(NotificationsView.alerts(for: try config(push: sends, me: me).me, sendsToDevices: sends))
            return part.blocks.flatMap(\.fields).contains { $0.key == "push_relay" }
        }
        XCTAssertTrue(try relay(owner, sends: true))
        XCTAssertFalse(try relay(owner, sends: false))
        XCTAssertFalse(try relay(admin, sends: true))
    }

    func testAnythingElseLeadsNowhere() {
        for path in ["", "#/", "status", "https://example.com/", "#//example.com", "#/search?open=12a", "#/search?open=", "#/search?open=-1",
                     "#/search?open=99999999999999999999", "#/a b", "#/../x", "#/status\n", "#/x#y", "#/" + String(repeating: "a", count: 999)] {
            XCTAssertNil(Route.from(path: path), path)
        }
    }

    /// A browser keeps its globe; an iPad gets the iPad's picture, an iPhone or a nameless app the iPhone's.
    func testADeviceGetsItsOwnPicture() throws {
        func device(_ kind: String, _ name: String) throws -> PushDevices.Row {
            let list: PushDevices = try NasbyClient.decode(Data(#"{"relay": true, "devices": [{"id": 1, "kind": "\#(kind)", "name": "\#(name)", "here": false}]}"#.utf8))
            return try XCTUnwrap(list.devices.first)
        }
        XCTAssertEqual(NotificationsView.icon(try device("apns", "iPad")), "ipad")
        XCTAssertEqual(NotificationsView.icon(try device("apns", "iPhone")), "iphone")
        XCTAssertEqual(NotificationsView.icon(try device("apns", "")), "iphone")
        XCTAssertEqual(NotificationsView.icon(try device("web", "Safari on iPad")), "globe")
    }

    func testATapIsHeldUntilItsTaken() {
        let pushes = pushes()
        pushes.tapped("#/settings/alerts")
        XCTAssertEqual(pushes.pending, .setting("alerts"))
        XCTAssertEqual(pushes.take(), .setting("alerts"))
        XCTAssertNil(pushes.take())
    }

    // ---------------------------------------------------------------- settings

    func testWhoHasTheRow() throws {
        let owner = #"{"owner": true, "name": "Owner", "role": "owner"}"#, viewer = #"{"owner": false, "name": "Vi", "role": "viewer"}"#
        XCTAssertTrue(NotificationsView.isOffered(by: try config(push: true, me: owner)))
        XCTAssertTrue(NotificationsView.isOffered(by: try config(push: true, me: viewer)))
        XCTAssertTrue(NotificationsView.isOffered(by: try config(push: false, me: owner)))
        XCTAssertFalse(NotificationsView.isOffered(by: try config(push: false, me: viewer)))
        XCTAssertFalse(NotificationsView.isOffered(by: nil))
    }

    func testTheAlertsLeftConnectionsAndAreStillFound() throws {
        XCTAssertFalse(SettingGroup.all.flatMap(\.parts).contains { $0.id == "alerts" })
        let owner = try config(push: true)
        XCTAssertEqual(SettingHit.find("ntfy", in: SettingHit.all(for: owner.me)).first?.path, "Notifications › Alerts")
        XCTAssertEqual(GoTo.find("notifications", for: owner).first?.words, "Notifications")
        let viewer = try config(push: true, me: #"{"owner": false, "name": "Vi", "role": "viewer"}"#)
        XCTAssertEqual(GoTo.find("notifications", for: viewer).map(\.words), ["Notifications"])
        let older = try config(push: false, me: #"{"owner": false, "name": "Vi", "role": "viewer"}"#)
        XCTAssertEqual(GoTo.find("notifications", for: older).map(\.words), [])
        XCTAssertEqual(SettingPageView.way("notifications", for: older.me), .notifications)
    }

    // ---------------------------------------------------------------- what the NAS is told

    private let apple = Data([0xab, 0x01, 0xff])

    func testSigningInAsksOnceAndGivesThisIPhoneToTheNAS() async throws {
        let pushes = pushes(), session = await session(push: true, pushes)
        await pushes.follow(session)
        await pushes.received(apple)
        await pushes.follow(session)
        await pushes.received(apple)
        XCTAssertEqual(ios.asks, 1)
        XCTAssertEqual(toPush, ["POST /api/push"])
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(Told.bodies.value[0].utf8)) as? [String: String])
        XCTAssertEqual(body, ["kind": "apns", "token": "ab01ff", "key": Push.key(in: keychain), "env": "sandbox"])
        XCTAssertEqual(pushes.deviceID, 1)
        // Another token from Apple is told, and what the NAS had under the last one goes
        await pushes.received(Data([1]))
        XCTAssertEqual(toPush, ["POST /api/push", "POST /api/push", "DELETE /api/push/1"])
        XCTAssertEqual(pushes.deviceID, 2)
    }

    func testAnOlderNASIsNeverAsked() async {
        let pushes = pushes(), session = await session(push: false, pushes)
        await pushes.follow(session)
        await pushes.received(apple)
        XCTAssertEqual(ios.asks, 0)
        XCTAssertEqual(ios.registers, 0)
        XCTAssertEqual(toPush, [])
    }

    func testSwitchedOffStaysOffThroughAStart() async {
        let first = pushes(), session = await session(push: true, first)
        await first.follow(session)
        await first.received(apple)
        let why = await first.turnOff(session)
        XCTAssertNil(why)
        XCTAssertEqual(toPush, ["POST /api/push", "DELETE /api/push/1"])
        XCTAssertNil(first.deviceID)
        // The next start of the app
        let next = pushes()
        XCTAssertTrue(next.isOff)
        await next.follow(session)
        await next.received(apple)
        XCTAssertEqual(toPush.count, 2)
        // And on again
        await next.turnOn(session)
        await next.received(apple)
        XCTAssertEqual(toPush.last, "POST /api/push")
    }

    func testSwitchedOnAgainNothingGoesWithTheOldAddress() async {
        let pushes = pushes(), session = await session(push: true, pushes)
        await pushes.follow(session)
        await pushes.received(apple)
        _ = await pushes.turnOff(session)
        await pushes.turnOn(session)
        XCTAssertEqual(toPush, ["POST /api/push", "DELETE /api/push/1"], "Not before iOS has said the address anew")
        await pushes.received(Data([2]))
        XCTAssertEqual(toPush, ["POST /api/push", "DELETE /api/push/1", "POST /api/push"])
    }

    func testSwitchingOffWithTheNASAwayIsSaidAndToldLater() async {
        let pushes = pushes(), session = await session(push: true, pushes)
        await pushes.follow(session)
        await pushes.received(apple)
        Told.down.value = ["DELETE /api/push/1"]
        let why = await pushes.turnOff(session)
        XCTAssertNotNil(why)
        XCTAssertEqual(ios.unregisters, 1)
        XCTAssertEqual(pushes.deviceID, 1)
        Told.down.value = []
        await pushes.follow(session)
        XCTAssertNil(pushes.deviceID)
    }

    func testRefusedByIOSNothingIsSent() async {
        ios.status = .denied
        let pushes = pushes(), session = await session(push: true, pushes)
        await pushes.follow(session)
        await pushes.received(apple)
        XCTAssertEqual(ios.registers, 0)
        XCTAssertEqual(pushes.status, .denied)
    }

    func testSigningOutDoesNotWaitAndTheKeyGoes() async throws {
        let pushes = pushes(), session = await session(push: true, pushes)
        await pushes.follow(session)
        await pushes.received(apple)
        Told.down.value = ["DELETE /api/push/1"]
        await session.signOut()
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertNil(keychain.get("push.key"))
        XCTAssertNil(pushes.deviceID)
        XCTAssertEqual(ios.clears, 1, "What lies on the lock screen shows this account's words")
        // It tries all the same, and the sign-out reaches the NAS whatever came of it
        for _ in 0..<100 where !Told.asked.value.contains("POST /api/logout") { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(toPush.last, "DELETE /api/push/1")
        XCTAssertTrue(Told.asked.value.contains("POST /api/logout"))
    }
}
