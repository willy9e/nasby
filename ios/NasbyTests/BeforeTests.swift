import XCTest
@testable import Nasby

/// The app works with a NAS from before 0.40.0, which knows only the old names, and with a newer one. No server needed: the replies are
/// made here.
final class BeforeTests: XCTestCase {
    private final class Told: URLProtocol {
        struct Reply { var body = "{}"; var headers: [String: String] = [:] }
        static let answer = Locked<(@Sendable (URLRequest) -> Reply)?>(nil)
        static let asked = Locked<[(request: URLRequest, body: String)]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            var sent = request.httpBody ?? Data()
            if let stream = request.httpBodyStream {
                stream.open()
                var buffer = [UInt8](repeating: 0, count: 4096)
                while case let n = stream.read(&buffer, maxLength: buffer.count), n > 0 { sent.append(buffer, count: n) }
                stream.close()
            }
            Self.asked.value.append((request, String(decoding: sent, as: UTF8.self)))
            guard let url = request.url, let reply = Self.answer.value?(request),
                  let http = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1",
                                             headerFields: reply.headers.merging(["Content-Type": "application/json"]) { $1 }) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(token: String? = "abc", _ answer: @escaping @Sendable (URLRequest) -> Told.Reply) -> NasbyClient {
        Told.answer.value = answer
        Told.asked.value = []
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://nas:8484")!, token: token, session: URLSession(configuration: setup))
    }

    private func reply(_ headers: [String: String]) -> HTTPURLResponse {
        HTTPURLResponse(url: URL(string: "http://nas:8484/api/login")!, statusCode: 200, httpVersion: nil, headerFields: headers)!
    }

    // ---------------------------------------------------------------- the session

    func testSigningInTakesTheTokenUnderEitherName() async throws {
        for name in ["nasby_session", "onenas_session"] {
            let c = nas(token: nil) { _ in .init(body: #"{"ok": true}"#, headers: ["Set-Cookie": "\(name)=tok; HttpOnly; Path=/"]) }
            try await c.login(password: "pw")
            XCTAssertEqual(c.token, "tok", name)
        }
    }

    func testARequestCarriesTheSessionUnderBothNames() throws {
        let c = nas { _ in .init() }
        XCTAssertEqual(c.request("/api/config").value(forHTTPHeaderField: "Cookie"), "nasby_session=abc; onenas_session=abc")
        XCTAssertEqual(c.sessionCookies.map { "\($0.name)=\($0.value)" }, ["nasby_session=abc", "onenas_session=abc"])
        let web = WebPages.cookies(token: "abc", for: URL(string: "http://nas:8484")!)
        XCTAssertEqual(web.map(\.name), ["nasby_session", "onenas_session"])
        XCTAssertTrue(web.allSatisfy { $0.isHTTPOnly && $0.value == "abc" })
    }

    // ---------------------------------------------------------------- headers

    func testAFilesStateIsReadUnderEitherName() {
        XCTAssertEqual(NasbyClient.state(in: reply(["X-Nasby-State": "new"])), "new")
        XCTAssertEqual(NasbyClient.state(in: reply(["X-OneNAS-State": "old"])), "old")
        XCTAssertEqual(NasbyClient.state(in: reply(["X-Nasby-State": "new", "X-OneNAS-State": "old"])), "new")
        XCTAssertNil(NasbyClient.state(in: reply([:])))
    }

    func testAPageAskingByItselfSaysSoUnderBothNames() async {
        let c = nas { _ in .init() }
        await NasbyClient.byItself {
            let asked = c.request("/api/stats")
            XCTAssertEqual(asked.value(forHTTPHeaderField: "X-Nasby-By-Itself"), "1")
            XCTAssertEqual(asked.value(forHTTPHeaderField: "X-OneNAS-By-Itself"), "1")
        }
        XCTAssertNil(c.request("/api/stats").value(forHTTPHeaderField: "X-Nasby-By-Itself"))
    }

    // ---------------------------------------------------------------- settings and options

    func testTheAddressSettingGoesByTheNameTheNASSent() async throws {
        for name in ["nasby_url", "onenas_url"] {
            let c = nas { _ in .init(body: #"{"values": {"\#(name)": "http://a", "trash_days": 30}}"#) }
            let shown = try await c.nasSettings()
            XCTAssertEqual(shown.values["nasby_url"], .s("http://a"), name)
            let saved = try await c.save(settings: ["nasby_url": .s("http://b")])
            XCTAssertEqual(saved.values["nasby_url"], .s("http://a"), name)
            XCTAssertEqual(Told.asked.value.last?.body, #"{"\#(name)":"http:\/\/b"}"#)
        }
    }

    func testTheOptionGoesByTheNameTheNASSent() async throws {
        for name in ["apps.hide_nasby", "apps.hide_onenas"] {
            let c = nas { request in
                request.url?.path == "/api/config"
                    ? .init(body: #"{"version": "0.39.0", "me": {"name": "", "role": "editor", "owner": true}, "immich": false, "inbox": "Inbox", "ui": {"\#(name)": true}, "ui_locked": {}}"#)
                    : .init(body: #"{"prefs": {"\#(name)": true}, "defaults": {"\#(name)": false}, "locked": {}}"#)
            }
            let got = try await c.options()
            XCTAssertEqual(got.prefs["apps.hide_nasby"], .flag(true), name)
            XCTAssertEqual(got.defaults?["apps.hide_nasby"], .flag(false), name)
            _ = try await c.change(options: ["apps.hide_nasby": .flag(false)])
            XCTAssertEqual(Told.asked.value.last?.body, #"{"\#(name)":false}"#)
            _ = try await c.change(options: ["apps.hide_nasby": .flag(false)], of: 3)
            XCTAssertEqual(Told.asked.value.last?.body, #"{"prefs":{"\#(name)":false}}"#)
        }
    }

    /// What this iPhone kept before the update is still the account's choice, whether it had reached the NAS or not.
    func testOptionsKeptOnTheIPhoneAreCarriedOver() throws {
        let suite = "BeforeTests"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        OptionsKept(who: "me", said: ["apps.hide_onenas": .flag(false)], fixed: [:], unsent: ["apps.hide_onenas": .flag(true)]).save(to: defaults)
        let kept = try XCTUnwrap(OptionsKept.load(from: defaults))
        XCTAssertEqual(kept.held, ["apps.hide_nasby": .flag(true)])
        XCTAssertEqual(kept.said, ["apps.hide_nasby": .flag(false)])
    }

    // ---------------------------------------------------------------- the settings file

    func testSettingsFilesOfBothFormatsOpen() async throws {
        for format in ["nasby-settings", "onenas-settings"] {
            let c = nas { _ in .init(body: #"{"format": "\#(format)", "version": 1}"#) }
            let file = try await c.settingsFile()
            XCTAssertEqual(file.name, "nasby-settings.json", format)
        }
        let c = nas { _ in .init(body: #"{"format": "something-else"}"#) }
        do {
            _ = try await c.settingsFile()
            XCTFail("Taken for a settings file")
        } catch { XCTAssertEqual(error as? APIError, .notNasby) }
    }

    func testTheVersionThatMadeAFileIsReadUnderEitherName() async throws {
        for key in ["nasby", "onenas"] {
            let c = nas { request in
                request.url?.path == "/api/health" ? .init(body: #"{"ok": true, "version": "0.40.0"}"#)
                    : .init(body: #"{"\#(key)": "0.24.0"}"#)
            }
            let plan = try await c.settingsFilePlan("{}", replace: false)
            XCTAssertEqual(plan.nasby?.text, "0.24.0", key)
        }
    }

    // ---------------------------------------------------------------- what's shown

    func testTheResetCommandFitsTheNAS() {
        XCTAssertEqual(Before.resetCommand(on: "0.39.0"), "docker compose exec web python -m onenas.reset_password")
        XCTAssertEqual(Before.resetCommand(on: "0.40.0"), "docker compose exec web python -m nasby.reset_password")
        XCTAssertEqual(Before.resetCommand(on: nil), "docker compose exec web python -m nasby.reset_password")
    }

    func testTheFolderOfEarlierVersionsFitsTheNAS() {
        XCTAssertEqual(Before.versionsFolder(on: "0.39.0"), ".onenas-versions")
        XCTAssertEqual(Before.versionsFolder(on: "0.40.0"), ".nasby-versions")
    }

    func testASignInFromUnderTheOldNameIsThisApp() {
        XCTAssertTrue(SecurityView.isThisApp("OneNAS-iOS/0.2.0"))
        XCTAssertTrue(SecurityView.isThisApp("Nasby-iOS/0.3.0"))
        XCTAssertFalse(SecurityView.isThisApp("Safari"))
    }

    func testTheWebPageIsToldUnderBothNames() {
        let script = WebPages.Look(mode: .dark, pick: 0x8b7cf6, letters: 100).script
        for prefix in ["nasby", "onenas"] {
            for name in ["mode", "accent", "accentCss"] { XCTAssertTrue(script.contains("localStorage.setItem(\"\(prefix).\(name)\""), "\(prefix).\(name)") }
            XCTAssertTrue(script.contains("sessionStorage.setItem(\"\(prefix).profileLater\""), prefix)
        }
    }
}
