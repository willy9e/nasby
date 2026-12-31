import XCTest
@testable import Nasby

/// NASes, each at an address of its own, that know who may sign in and nothing else.
final class FakeNAS: URLProtocol {
    struct NAS {
        /// Whose each sign-in is, as the NAS says it.
        var people: [String: String] = [:]
        /// The sign-in that a password makes, by the name it goes with ("" is the owner's).
        var passwords: [String: String] = [:]
        /// The keys it has given to phones for sending. Only the NAS that made one knows it.
        var keys: Set<String> = []
        /// A code that has to be typed as well. It's good for one sign-in, as an authenticator's is.
        var code: String?
        /// The Nasby it runs.
        var version = "0.40.0"
        /// What it has trouble with.
        var trouble: Set<String> = []
        /// What it does without the iPhone hearing of it: the answer is lost on the way.
        var loses: Set<String> = []
        /// Sends whoever comes on to there: "https://home.lan".
        var sendsOn: String?
        /// How long it takes to answer, in seconds.
        var takes: TimeInterval = 0
        /// Where a phone's files go when it doesn't say. Without one it has no such page.
        var phonesInto: String?
        /// The numbers of the keys it lists there: those of whoever asks, and nobody else's.
        var phones: [Int] = []
        /// The codes it gave after the other service's sign-in, with the sign-in each makes, and what the app showed of its proof.
        var appCodes: [String: String] = [:], challenge = ""
        /// What it says of its door. That's also whether its owner has a name ("named").
        var door = #"{"needs_password": false, "accounts": true}"#
        /// What it won't have, by the path, and why.
        var refuses: [String: (status: Int, why: String)] = [:]
        /// The options of whoever is signed in, as the web has them.
        var options: String?
        /// The owner is told of everybody's sign-ins, and whose each is.
        var listsEverybody = false
        /// The password of whoever is signed in, for where it's asked for once more.
        var secret = "harbor"
        /// How long it takes to say that the owner's password has changed. By then it has signed everybody out.
        var takesToRenew: TimeInterval = 0
        /// The accounts there are besides the owner's, and how a forgotten password is reset. What becomes of them: PeopleAccountsTests.
        var accounts = "[]", reset = #"{"email": "", "can_send": false}"#
        /// How many of the owner's recovery codes haven't been used yet.
        var codesLeft = 8
        /// Whether it takes files.
        var takesFiles = false
        /// Where everybody's private folders are.
        var homes = "Users"
        /// A private folder can't follow the name of its account just now.
        var isStuck = false
    }

    static let owner = with(["owner": true, "name": "Owner", "role": "owner"], in: runs)
    static let kim = with(["owner": false, "name": "Kim", "role": "editor", "level": "editor", "rights": Right.allCases.map(\.rawValue), "admin": false, "folders": [String]()])
    /// An owner who hasn't said yet who they are, and one who has.
    static let unnamed = with(["owner": true, "name": "Owner", "login": "", "email": "", "role": "owner", "needs_profile": true], in: runs)
    static func known(as name: String, login: String, email: String = "") -> String {
        with(["owner": true, "name": name, "login": login, "email": email, "role": "owner", "needs_profile": false], in: runs)
    }
    /// What the NAS says of its owner besides: every switch.
    private static let runs = with(["level": "owner", "rights": Right.allCases.map(\.rawValue), "admin": true, "folders": [String]()])
    /// Somebody as the NAS tells of them.
    static func person(_ name: String, login: String? = nil, level: String, rights: [Right] = Right.allCases, folders: [String] = [], email: String = "",
                       twofa: Bool = false) -> String {
        let login = login ?? name.lowercased(), isOwner = level == "owner"
        return with(["owner": isOwner, "name": name, "login": login, "email": email, "role": isOwner ? "owner" : rights.contains(.organize) ? "editor" : "viewer",
                     "level": level, "rights": rights.map(\.rawValue), "admin": isOwner || level == "admin", "folders": folders, "needs_profile": false,
                     "twofa": twofa, "home": isOwner ? NSNull() : "Users/\(login)"])
    }
    /// Three of the approved picture.
    static let sam = person("Sam", level: "owner", email: "sam@example.com"), alex = person("Alex", level: "admin")
    static let mira = person("Mira", level: "contributor", rights: [.add, .ask], folders: ["Photos", "House"])

    /// What it says of somebody, with some of it changed.
    static func with(_ changes: [String: Any], in me: String = "{}") -> String {
        let now = try? JSONSerialization.data(withJSONObject: read(me).merging(changes) { $1 }, options: .sortedKeys)
        return String(decoding: now ?? Data(), as: UTF8.self)
    }
    private static func read(_ me: String) -> [String: Any] { (try? JSONSerialization.jsonObject(with: Data(me.utf8))) as? [String: Any] ?? [:] }
    /// Who that is, however they signed in.
    private static func who(_ me: String) -> String {
        let me = read(me)
        return me["owner"] as? Bool == true ? "the owner" : (me["login"] ?? me["name"]) as? String ?? ""
    }

    /// By address: "http://home.lan".
    static let there = Locked<[String: NAS]>([:])
    /// "GET http://home.lan/api/config abc", with the sign-in it was asked with.
    static let asked = Locked<[String]>([])
    /// What was sent along when somebody signed in, made a password or changed their details.
    static let told = Locked<[(path: String, what: [String: String])]>([])
    /// The files that it took, as they came.
    static let took = Locked<[Data]>([])
    /// Every change it was asked for, with all that was sent along: "PUT /api/accounts/4".
    static let sent = Locked<[(what: String, body: J)]>([])

    static func client(at base: URL, with token: String? = nil) -> NasbyClient {
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [FakeNAS.self]
        return NasbyClient(base: base, token: token, session: URLSession(configuration: setup))
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() { NSObject.cancelPreviousPerformRequests(withTarget: self) }

    /// As it was when it was asked, and where that is.
    private var nas = NAS(), address = ""
    private var sign: String? { request.value(forHTTPHeaderField: "Cookie")?.split(separator: ";").first?.replacingOccurrences(of: "\(NasbyClient.cookieName)=", with: "") }

    override func startLoading() {
        guard let url = request.url, var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return }
        (parts.path, parts.query) = ("", nil)
        Self.asked.value.append(["\(request.httpMethod ?? "GET") \(url.absoluteString)", sign].compactMap(\.self).joined(separator: " "))
        address = parts.string ?? ""
        guard let there = Self.there.value[address] else { return client!.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost)) }
        nas = there
        // Whatever else is asked for meanwhile gets its answer meanwhile
        if nas.takes > 0 { perform(#selector(answer), with: nil, afterDelay: nas.takes) } else { answer() }
    }

    @objc private func answer() {
        guard let url = request.url else { return }
        if let there = nas.sendsOn { return send(on: there + url.path) }
        guard !nas.trouble.contains(url.path) else { return say(#"{"detail": "Not just now"}"#, status: 500) }
        let typed = request.httpMethod == "GET" ? [:] : typed()
        if !typed.isEmpty { Self.told.value.append((url.path, typed)) }
        if let method = request.httpMethod, method != "GET" { Self.sent.value.append(("\(method) \(url.path)", whole)) }
        if let no = nas.refuses[url.path] { return say(#"{"detail": "\#(no.why)"}"#, status: no.status) }
        switch url.path {
        case "/api/send":           // with nothing in it, which is how the app asks whether a key is known here
            let key = request.value(forHTTPHeaderField: "Authorization")?.replacingOccurrences(of: "Bearer ", with: "") ?? ""
            if nas.keys.contains(key) { say(#"{"detail": "Nothing was sent."}"#, status: 400) } else { say(#"{"detail": "This key isn't valid."}"#, status: 401) }
        case "/api/health": say(#"{"ok": true, "version": "\#(nas.version)"}"#)
        case "/api/auth/state": say(nas.door)
        case "/api/config":
            guard let me = sign.flatMap({ nas.people[$0] }) else { return say(#"{"detail": "Please sign in"}"#, status: 401) }
            say(#"{"version": "\#(nas.version)", "me": \#(me), "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": [], "ui": \#(nas.options ?? "null")}"#)
        case "/api/login", "/api/reset/finish":
            guard request.httpMethod == "POST" else { return say(#"{"detail": "Method Not Allowed"}"#, status: 405) }
            guard let new = nas.passwords[typed["name"]?.lowercased() ?? ""] else { return say(#"{"detail": "Wrong password"}"#, status: 401) }
            if let code = nas.code {
                guard typed["code"] == code else { return say(#"{"detail": "Enter the code from your authenticator app", "needs_code": true}"#, status: 401) }
                Self.there.value[address]?.code = "used"
            }
            say(#"{"ok": true}"#, signIn: new)
        case "/api/signin/app":
            let proof = typed["verifier"] ?? "", code = typed["code"] ?? ""
            guard let new = nas.appCodes[code], ServiceSignIn.challenge(for: proof) == nas.challenge else {
                return say(#"{"detail": "That took too long", "signin": "old"}"#, status: 401)
            }
            Self.there.value[address]?.appCodes[code] = nil        // good once
            say(#"{"ok": true}"#, signIn: new)
        case "/api/setup/password":
            let unsaid = nas.door.contains("named") ? Self.unnamed : Self.owner
            let now = typed["login"].map { Self.known(as: typed["name"] ?? "", login: $0, email: typed["email"] ?? "") } ?? unsaid
            Self.there.value[address]?.people["first"] = now
            Self.there.value[address]?.door = nas.door.replacingOccurrences(of: #""needs_password": true"#, with: #""needs_password": false"#)
            say(#"{"ok": true}"#, signIn: "first")
        case let path where ["/api/me", "/api/security", "/api/accounts", "/api/reset/setup", "/api/settings", "/api/file/"].contains(where: path.hasPrefix):
            guard let sign, let me = nas.people[sign] else { return say(#"{"detail": "Please sign in"}"#, status: 401) }
            own(path, of: me, signedInWith: sign, typed)
        case "/api/prefs":
            guard sign.flatMap({ nas.people[$0] }) != nil else { return say(#"{"detail": "Please sign in"}"#, status: 401) }
            let now = Self.with(Self.read(String(decoding: body, as: UTF8.self)), in: nas.options ?? "{}")
            Self.there.value[address]?.options = now
            say(#"{"prefs": \#(now), "locked": {}}"#)
        case "/api/fs/upload" where nas.takesFiles:
            guard sign.flatMap({ nas.people[$0] }) != nil else { return say(#"{"detail": "Please sign in"}"#, status: 401) }
            Self.took.value.append(body)
            say(#"{"path": "Photos/paper.pdf", "bytes": \#(body.count)}"#)
        case "/api/phone" where nas.phonesInto != nil:
            let theirs = nas.phones.map { #"{"id": \#($0), "name": "iPhone"}"# }.joined(separator: ", ")
            say(#"{"id": 8, "key": "on_new", "url": "\#(address)/api/send", "devices": [\#(theirs)], "folder": "\#(nas.phonesInto ?? "")"}"#)
        default: say(#"{"detail": "Not Found"}"#, status: 404)
        }
    }

    /// What somebody sees and changes of their own account, by the rules of accounts.py and setup.py.
    private func own(_ path: String, of me: String, signedInWith sign: String, _ typed: [String: String]) {
        let who = Self.who(me), isOwners = who == "the owner"
        let runsIt = isOwners || Self.read(me)["admin"] as? Bool == true
        let theirs = nas.people.filter { Self.who($0.value) == who }.keys.sorted()
        func no(_ status: Int, _ why: String) { say(#"{"detail": "\#(why)"}"#, status: status) }
        /// Whichever way they signed in, it's the same person.
        func change(_ changes: [String: Any]) -> String {
            let now = Self.with(changes, in: me)
            for sign in theirs { Self.there.value[address]?.people[sign] = now }
            return now
        }
        func signOut(_ signs: [String]) { for sign in signs { Self.there.value[address]?.people[sign] = nil } }

        let parts = path.components(separatedBy: "/")           // "/api/me/sessions/others/end"
        switch path {
        case "/api/me" where request.httpMethod == "GET": say(me)
        case "/api/me" where isOwners:
            say(change(["name": typed["name"] ?? "", "login": typed["login"] ?? "", "email": typed["email"] ?? "", "needs_profile": false]))
        case "/api/me":
            guard typed["login"] == nil else { return no(403, "Only whoever runs Nasby can change the name you sign in with") }
            say(change(["name": typed["name"].flatMap { $0.isEmpty ? nil : $0 } ?? who]))
        case "/api/me/sessions":
            let when = #""created": "2026-01-17T09:00:00Z", "last_seen": "2026-03-17T09:00:00Z""#
            say("[" + theirs.map { #"{"id": "\#($0)", "ip": "192.168.1.20", "agent": "Safari on Mac", \#(when), "current": \#($0 == sign)}"# }.joined(separator: ", ") + "]")
        case let path where path.hasPrefix("/api/me/sessions/"):
            let out = theirs.filter { $0 != sign && [$0, "others"].contains(parts[4]) }
            signOut(out)
            say(#"{"ended": \#(out.count)}"#)
        case "/api/security" where isOwners && nas.listsEverybody:
            let when = #""created": "2026-01-17T09:00:00Z", "last_seen": "2026-03-17T09:00:00Z""#
            let all = nas.people.sorted { $0.key < $1.key }.map { id, me in
                let who = Self.who(me)
                return #"{"id": "\#(id)", "ip": "192.168.1.20", "agent": "Safari on Mac", \#(when), "current": \#(id == sign), "who": "\#(who == "the owner" ? "" : who)"}"#
            }
            say(#"{"twofa": false, "recovery_left": 0, "sessions": [\#(all.joined(separator: ", "))]}"#)
        case let path where path.hasPrefix("/api/security/sessions/") && isOwners:
            let out = nas.people.keys.filter { $0 != sign && $0 == parts[4] }
            signOut(out)
            say(#"{"ended": \#(out.count)}"#)
        case "/api/me/password" where isOwners: no(400, "Change the owner's password in Settings → Security")
        case "/api/settings/password" where !isOwners: no(403, "Only the owner can do that")
        case "/api/me/password", "/api/settings/password":
            guard typed["current_password"] == nas.secret else { return no(403, "Your current password isn't right") }
            Self.there.value[address]?.secret = typed["password"] ?? ""
            guard isOwners else {
                signOut(theirs.filter { $0 != sign })
                return say(#"{"ok": true}"#)
            }
            let new = "new-\(sign)"
            Self.there.value[address]?.people = [new: me]
            perform(#selector(renew), with: new, afterDelay: nas.takesToRenew)
        case "/api/security" where isOwners: say(#"{"twofa": \#(Self.read(me)["twofa"] as? Bool ?? false), "recovery_left": \#(nas.codesLeft), "sessions": []}"#)
        case "/api/me/2fa/start" where runsIt:
            guard typed["password"] == nas.secret else { return no(403, "Your password isn't right") }
            say(#"{"secret": "MZXW6YTBOI", "uri": "otpauth://totp/Nasby?secret=MZXW6YTBOI", "qr": ""}"#)
        case "/api/me/2fa/confirm" where runsIt:
            guard typed["code"] == "314159" else { return no(400, "That code isn't right. Check the time on your phone is set automatically, and try the newest code") }
            _ = change(["twofa": true])
            Self.there.value[address]?.codesLeft = 2
            say(#"{"ok": true, "recovery_codes": ["dune-lark-11", "dune-lark-12"]}"#)
        case "/api/me/2fa/recovery":
            guard typed["password"] == nas.secret else { return no(403, "Your password isn't right") }
            Self.there.value[address]?.codesLeft = 2
            say(#"{"recovery_codes": ["fern-wren-21", "fern-wren-22"]}"#)
        case "/api/me/2fa/disable":
            guard typed["password"] == nas.secret else { return no(403, "Your password isn't right") }
            _ = change(["twofa": false])
            say(#"{"ok": true}"#)
        case let path where path.hasPrefix("/api/accounts") && runsIt:
            let method = request.httpMethod ?? "GET", reply = nas.manage(method, Array(parts.dropFirst(3)), whole, isOwners: isOwners)
            if method != "GET" { Self.there.value[address]?.accounts = nas.accounts }
            say(reply.text, status: reply.status)
        case "/api/settings" where runsIt: say(#"{"values": {"homes_folder": "\#(nas.homes)"}}"#)
        case "/api/reset/setup" where isOwners: say(nas.reset)
        case let path where path.hasPrefix("/api/file/"): say("paper")
        default: isOwners ? no(404, "Not Found") : no(403, "Your account can't do that")
        }
    }
    @objc private func renew(_ sign: String) { say(#"{"ok": true}"#, signIn: sign) }

    /// As the Tailscale add-on does it, and iOS then asks with a GET whatever it was.
    private func send(on place: String) {
        guard let old = request.url, let new = URL(string: place), let client,
              let http = HTTPURLResponse(url: old, statusCode: 301, httpVersion: "HTTP/1.1", headerFields: ["Location": place]) else { return }
        var next = URLRequest(url: new)
        next.setValue(request.value(forHTTPHeaderField: "Cookie"), forHTTPHeaderField: "Cookie")
        client.urlProtocol(self, wasRedirectedTo: next, redirectResponse: http)
    }

    /// What was sent along. It can be read only once.
    private lazy var body: Data = {
        var body = request.httpBody ?? Data()
        if let stream = request.httpBodyStream {
            stream.open()
            defer { stream.close() }
            var some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { body.append(contentsOf: some[..<n]) }
        }
        return body
    }()
    private var whole: J { (try? JSONDecoder().decode(J.self, from: body)) ?? .null }
    private func typed() -> [String: String] { (try? JSONDecoder().decode([String: String].self, from: body)) ?? [:] }

    private func say(_ text: String, status: Int = 200, signIn: String? = nil) {
        guard !nas.loses.contains(request.url?.path ?? "") else { return client!.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost)) }
        var fields = ["Content-Type": "application/json"]
        if let signIn { fields["Set-Cookie"] = "\(NasbyClient.cookieName)=\(signIn); HttpOnly; Path=/; SameSite=strict" }
        guard let url = request.url, let client,
              let http = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: fields) else { return }
        client.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
        client.urlProtocol(self, didLoad: Data(text.utf8))
        client.urlProtocolDidFinishLoading(self)
    }
}

/// The place in the Files app, on paper.
final class FilesNoted: FilesApp {
    var somethingWaits = false
    /// How long iOS takes to take the place away.
    var takes = Duration.milliseconds(50)
    /// How often it was asked for what waits, how often the place was taken away, and how often iOS was told of it.
    private(set) var asked = 0, gone = 0, told = 0

    override func put(_ name: String) async { told += 1 }
    override func takeAway() async -> Bool {
        try? await Task.sleep(for: takes)
        (gone, somethingWaits) = (gone + 1, false)
        return true
    }
    override func waits() async -> Bool {
        asked += 1
        return somethingWaits
    }
}

/// A Mac backs no photos up: there the switch reads off whatever was chosen.
@MainActor
func assertBackupOn(_ message: String = "", file: StaticString = #filePath, line: UInt = #line) {
    XCTAssertEqual(PhotoBackup.shared.isOn, !ThisDevice.isMac, message, file: file, line: line)
}

/// An app by itself: nothing of the one that the tests run in is touched.
@MainActor
struct FakeApp {
    let name: String, files: FilesNoted
    var keychain: Keychain { Keychain(service: name) }
    var store: SharedStore { SharedStore(name: name) }
    var defaults: UserDefaults { UserDefaults(suiteName: name)! }
    var scans: Scans { Scans(root: FileManager.default.temporaryDirectory.appendingPathComponent(name, isDirectory: true)) }

    init(for test: XCTestCase) {
        name = "address-tests-\(UUID().uuidString)"
        files = FilesNoted(defaults: UserDefaults(suiteName: name)!, store: SharedStore(name: name))
        Self.forgetPicked()
        test.addTeardownBlock { @MainActor [name, scans] in
            PhotoBackup.shared.belong(to: nil, by: nil)         // it's the app's own, and the next test is somebody else's
            try? FileManager.default.removeItem(at: scans.root)
            try? FileManager.default.removeItem(at: Self.picks(of: name))
            Keychain(service: name).set(nil, for: Session.tokenKey)
            (SharedStore(name: name).account, SharedStore(name: name).sending) = (nil, nil)
            UserDefaults(suiteName: name)?.removePersistentDomain(forName: name)
            Self.forgetPicked()
        }
    }

    /// What was picked and not sent is written down in one place for all (`Uploads.shared`), and stays there from one run to the next. A note
    /// goes to whoever signs in with the sign-in it was written with, under any name: the made-up ones are the same every time.
    private static func forgetPicked() { UserDefaults.standard.removeObject(forKey: "uploads.picked") }

    /// Before it has started, with what's saved.
    func closed(at address: String?, with token: String?) -> Session {
        defaults.set(address, forKey: Session.addressKey)
        keychain.set(token, for: Session.tokenKey)
        (FakeNAS.asked.value, FakeNAS.told.value, FakeNAS.took.value, FakeNAS.sent.value) = ([], [], [], [])
        return Session(defaults: defaults, keychain: keychain, store: store, files: files, scans: scans) { FakeNAS.client(at: $0, with: $1) }
    }

    /// As it's opened, with what's saved.
    func opened(at address: String? = "http://home.lan", with token: String? = "abc") async -> Session {
        let session = closed(at: address, with: token)
        await session.start()
        await files.last?.value
        return session
    }

    /// One that waits to be sent, called after whose it is.
    func scan(for who: String) throws {
        let paper = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).pdf")
        try Data("paper".utf8).write(to: paper)
        try scans.keep(paper, as: .init(name: "\(who).pdf", who: who))
    }

    /// A file to pick with Upload, and one that's there. For a quarter of a minute after a Nasby has answered at an address the app doesn't ask
    /// again before it sends, and what can't be read then has failed: it doesn't wait for the NAS. The test before may have had that answer.
    func pick(_ file: String) throws -> URL {
        let picked = Self.picks(of: name).appendingPathComponent(file)
        try FileManager.default.createDirectory(at: Self.picks(of: name), withIntermediateDirectories: true)
        try Data("paper".utf8).write(to: picked)
        return picked
    }
    private static func picks(of name: String) -> URL { FileManager.default.temporaryDirectory.appendingPathComponent("\(name)-picked", isDirectory: true) }

    /// How often the place in Files was taken away, once all that was to come of it has.
    func timesGone() async -> Int {
        await files.last?.value
        return files.gone
    }
}

#if os(iOS)
extension XCTestCase {
    /// Has a page on the screen until the test is over.
    @MainActor
    func show(_ page: UIViewController) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = page
        window.isHidden = false
        addTeardownBlock { @MainActor in
            window.isHidden = true
            window.rootViewController = nil
        }
        return window
    }
}
#endif

/// Going to another address, and what goes along.
@MainActor
final class AddressChangeTests: XCTestCase {
    private func doubt(_ work: () async throws -> Void) async -> Session.Doubt? {
        do {
            try await work()
            return nil
        } catch {
            return error as? Session.Doubt
        }
    }

    /// The sign-in isn't known there, so this one is left, and the place in the Files app with it.
    func testItIsAskedBeforeWhatWaitsInFilesGoes() async throws {
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner]), "http://other.lan": .init()]
        let app = FakeApp(for: self), session = await app.opened()
        XCTAssertEqual(session.phase, .signedIn)
        app.files.somethingWaits = true
        var asks = await doubt { try await session.changeAddress(to: "other.lan") }
        XCTAssertEqual(asks?.about, .sameNAS, "It could be this one, with the session over")
        XCTAssertTrue(asks?.words.hasSuffix(FilesApp.goesWithSigningOut) == true)
        var gone = await app.timesGone()
        XCTAssertEqual(gone, 0)
        XCTAssertEqual(session.phase, .signedIn, "Nothing has changed")
        XCTAssertEqual(session.address, "http://home.lan")
        XCTAssertEqual(app.keychain.get(Session.tokenKey), "abc")

        asks = await doubt { try await session.changeAddress(to: "other.lan", despite: [.otherNAS, .signingOut]) }
        XCTAssertNil(asks, "It was said yes to")
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertEqual(session.address, "http://other.lan")
        gone = await app.timesGone()
        XCTAssertEqual(gone, 1)
    }

    /// What was picked with Upload and isn't on the NAS yet stays behind as well. One question does for all of it.
    func testItIsAskedBeforeWhatWasPickedIsLeftBehind() async throws {
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner]), "http://other.lan": .init()]
        let app = FakeApp(for: self), session = await app.opened(), uploads = Uploads.shared
        let who = try XCTUnwrap(PhotoBackup.shared.who)
        addTeardownBlock { @MainActor in
            uploads.stop()
            uploads.forget(who)
        }
        FakeNAS.there.value["http://home.lan"] = nil
        uploads.send(files: [try app.pick("Lease.pdf")], to: "Documents", with: session)
        for _ in 0..<500 where !uploads.waits { try await Task.sleep(for: .milliseconds(20)) }
        // It could be the same NAS, with the session over. What goes when it's another one is said along with that
        let words = "It doesn't know your sign-in. If it's the same one, sign in there again, and the app carries on with what hasn't been sent yet. "
            + "If it's another one, nothing is taken along, and this \(ThisDevice.name) is signed out. If you sign out, Lease.pdf won't be sent."
        var asks = await doubt { try await session.changeAddress(to: "other.lan") }
        XCTAssertEqual(asks?.words, words)
        XCTAssertTrue(uploads.waits, "Nothing has changed")
        app.files.somethingWaits = true
        asks = await doubt { try await session.changeAddress(to: "other.lan") }
        XCTAssertEqual(asks?.words, "\(words) \(FilesApp.goesWithSigningOut)")

        asks = await doubt { try await session.changeAddress(to: "other.lan", despite: [.otherNAS, .signingOut]) }
        XCTAssertNil(asks, "One question did for all of it")
        XCTAssertEqual(session.address, "http://other.lan")
        let gone = await app.timesGone()
        XCTAssertEqual(gone, 1)
        // The app is opened again, back where it was picked: it says what never arrived
        let later = Uploads(scans: app.scans) { who }
        later.belong(to: who, by: "new", with: session)
        XCTAssertEqual(later.lost.map(\.names), [["Lease.pdf"]])
    }

    /// There it's said before the tap that signs out.
    func testSigningOutForgetsWhatWasPicked() async throws {
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner])]
        let app = FakeApp(for: self), session = await app.opened(), uploads = Uploads.shared
        let who = try XCTUnwrap(PhotoBackup.shared.who)
        FakeNAS.there.value = [:]
        uploads.send(files: [try app.pick("Lease.pdf")], to: "Documents", with: session)
        await session.signOut()
        let later = Uploads(scans: app.scans) { who }
        later.belong(to: who, by: "new", with: session)
        XCTAssertTrue(later.lost.isEmpty)
    }

    /// The app has something for the NAS at that address, so it's another one: what's asked is only about what goes.
    func testWhatGoesIsSaidAtTheAddressOfAnotherNAS() async throws {
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner]), "http://other.lan": .init()]
        let app = FakeApp(for: self), theirs = UUID().uuidString
        app.defaults.set(["http://home.lan": UUID().uuidString, "http://other.lan": theirs], forKey: Session.idsKey)
        try app.scan(for: "\(theirs) owner")
        let session = await app.opened()
        app.files.somethingWaits = true
        let asks = await doubt { try await session.changeAddress(to: "other.lan") }
        XCTAssertEqual(asks?.about, .signingOut)
        XCTAssertEqual(asks?.words, "The Nasby there doesn't know your sign-in, so this \(ThisDevice.name) would be signed out. \(FilesApp.goesWithSigningOut)")
    }

    func testNothingIsAskedWhenNothingWaitsInFiles() async throws {
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner]), "http://other.lan": .init()]
        let app = FakeApp(for: self), session = await app.opened()
        try await session.changeAddress(to: "other.lan")
        XCTAssertGreaterThan(app.files.asked, 0)
        XCTAssertEqual(session.phase, .signIn)
    }

    /// The same NAS somewhere else: the place stays, and what waits there goes to the new address.
    func testNothingIsAskedWhereTheSignInIsKnown() async throws {
        let nas = FakeNAS.NAS(people: ["abc": FakeNAS.owner])
        FakeNAS.there.value = ["http://home.lan": nas, "http://away.lan": nas]
        let app = FakeApp(for: self), session = await app.opened()
        app.files.somethingWaits = true
        try await session.changeAddress(to: "away.lan")
        let gone = await app.timesGone()
        XCTAssertEqual(gone, 0)
        XCTAssertEqual(app.files.asked, 0)
        XCTAssertEqual(app.store.account?.address.absoluteString, "http://away.lan")
        XCTAssertEqual(session.phase, .signedIn)
    }

    func testTheSecondQuestionComesAfterAYesToTheFirst() async throws {
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner]), "http://nas.example.com": .init()]
        let app = FakeApp(for: self), session = await app.opened()
        app.files.somethingWaits = true
        var asks = await doubt { try await session.changeAddress(to: "nas.example.com") }
        XCTAssertEqual(asks?.about, .inTheClear)
        XCTAssertFalse(FakeNAS.asked.value.contains("GET http://nas.example.com/api/config abc"), "The sign-in isn't sent there before a yes")
        asks = await doubt { try await session.changeAddress(to: "nas.example.com", despite: [.inTheClear]) }
        XCTAssertEqual(asks?.about, .sameNAS)
        asks = await doubt { try await session.changeAddress(to: "nas.example.com", despite: [.inTheClear, .otherNAS, .signingOut]) }
        XCTAssertNil(asks)
        XCTAssertEqual(session.address, "http://nas.example.com")
    }

    // ------------------------------------------------------------ whether it's the same NAS

    /// A NAS that has two addresses, and an app that was signed in at the first, with its photo backup on and a scan that waits.
    private func keeping(in app: FakeApp) async throws -> (session: Session, who: String) {
        let nas = FakeNAS.NAS(people: ["abc": FakeNAS.owner, "new": FakeNAS.owner], passwords: ["": "new"])
        FakeNAS.there.value = ["http://home.lan": nas, "http://away.lan": nas]
        let session = await app.opened(), who = try XCTUnwrap(PhotoBackup.shared.who)
        addTeardownBlock { @MainActor in PhotoBackup.Choices()[who] = .init() }
        PhotoBackup.shared.isOn = true
        try app.scan(for: who)
        return (session, who)
    }

    private func signIn(to session: Session) async throws { try await session.signIn(password: "harbor", name: nil, code: nil) }

    /// The session ended away from home, where only the NAS's other address leads to it. The backup was off from then on, and the
    /// scan wasn't found, without a word.
    func testItIsAskedWhetherANewAddressIsTheSameNAS() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        session.ended()
        session.changeServer()
        let asks = await doubt { try await session.connect(to: "away.lan") }
        XCTAssertEqual(asks?.about, .sameNAS)
        XCTAssertEqual(asks?.title, "Is this the same Nasby as at home.lan?")
        XCTAssertEqual(asks?.words, "If it is, the app carries on with photo backup and what hasn't been sent yet. If it's another one, nothing is taken along.")
        XCTAssertEqual(session.phase, .connect, "Nothing has changed")
        XCTAssertEqual(app.defaults.string(forKey: Session.addressKey), "http://home.lan")

        try await session.connect(to: "away.lan", despite: [.sameNAS])
        XCTAssertFalse(PhotoBackup.shared.isOn, "Nobody is signed in yet")
        try await signIn(to: session)
        XCTAssertEqual(session.address, "http://away.lan")
        XCTAssertEqual(PhotoBackup.shared.who, who)
        assertBackupOn()
        XCTAssertEqual(app.scans.all(of: who, signIn: nil).map(\.asksFirst), [nil], "It goes by itself")

        // Home again, and the session has ended once more: both addresses are known for one NAS
        session.ended()
        session.changeServer()
        try await session.connect(to: "home.lan")
        try await signIn(to: session)
        assertBackupOn()
    }

    /// Nobody's photos go to another NAS than the one they turned the backup on for.
    func testAnotherNASGetsNothingAndIsAskedAboutOnce() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        session.ended()
        session.changeServer()
        try await session.connect(to: "away.lan", despite: [.otherNAS])
        try await signIn(to: session)
        let there = try XCTUnwrap(PhotoBackup.shared.who)
        XCTAssertNotEqual(there, who)
        XCTAssertFalse(PhotoBackup.shared.isOn)
        XCTAssertTrue(app.scans.all(of: there, signIn: nil).isEmpty)

        // To the first one and back: neither is asked about
        for (address, account) in [("home.lan", who), ("away.lan", there)] {
            session.ended()
            session.changeServer()
            try await session.connect(to: address)
            try await signIn(to: session)
            XCTAssertEqual(PhotoBackup.shared.who, account)
            XCTAssertEqual(PhotoBackup.shared.isOn, !ThisDevice.isMac && account == who)
        }
    }

    /// An address that was only typed, of a NAS where nobody signed in, isn't the one that's asked about.
    func testItIsAskedAboutTheNASSomebodyWasSignedInAt() async throws {
        let app = FakeApp(for: self), (session, _) = try await keeping(in: app)
        FakeNAS.there.value["http://wrong.lan"] = .init()
        session.ended()
        session.changeServer()
        try await session.connect(to: "wrong.lan", despite: [.otherNAS])
        // The app was closed there
        let later = await app.opened(at: "http://wrong.lan", with: nil)
        later.changeServer()
        let asks = await doubt { try await later.connect(to: "away.lan") }
        XCTAssertEqual(asks?.title, "Is this the same Nasby as at home.lan?")
    }

    /// Somebody was signed in at both addresses before anything was kept, and the app took them for two NASes. It never asked,
    /// and the backup was off at one of them.
    func testItIsAskedWhereNothingIsKeptForTheOtherAddress() async throws {
        let app = FakeApp(for: self), there = UUID().uuidString
        app.defaults.set(["http://home.lan": UUID().uuidString, "http://away.lan": there], forKey: Session.idsKey)
        let (session, who) = try await keeping(in: app)
        session.ended()
        session.changeServer()
        var asks = await doubt { try await session.connect(to: "away.lan") }
        XCTAssertEqual(asks?.about, .sameNAS)
        try await session.connect(to: "away.lan", despite: [.sameNAS])
        try await signIn(to: session)
        XCTAssertEqual(PhotoBackup.shared.who, who)
        assertBackupOn()

        // Something is kept for that one, so it's another
        let two = FakeApp(for: self)
        two.defaults.set(["http://home.lan": UUID().uuidString, "http://away.lan": there], forKey: Session.idsKey)
        let next = try await keeping(in: two).session
        next.ended()
        next.changeServer()
        try two.scan(for: "\(there) owner")
        asks = await doubt { try await next.connect(to: "away.lan") }
        XCTAssertNil(asks)
    }

    /// A no holds for an address the app had known before, too, once somebody has signed in there. Whoever goes back before that, and
    /// takes the same address again, may have said it by mistake.
    func testANoIsForGood() async throws {
        let app = FakeApp(for: self)
        app.defaults.set(["http://home.lan": UUID().uuidString, "http://away.lan": UUID().uuidString], forKey: Session.idsKey)
        let (session, who) = try await keeping(in: app)
        session.ended()
        session.changeServer()
        try await session.connect(to: "away.lan", despite: [.otherNAS])
        session.changeServer()
        var asks = await doubt { try await session.connect(to: "away.lan") }
        XCTAssertEqual(asks?.title, "Is this the same Nasby as at home.lan?")
        try await session.connect(to: "away.lan", despite: [.otherNAS])
        try await signIn(to: session)
        XCTAssertNotEqual(PhotoBackup.shared.who, who)
        XCTAssertFalse(PhotoBackup.shared.isOn)

        for address in ["home.lan", "away.lan"] {
            session.ended()
            session.changeServer()
            asks = await doubt { try await session.connect(to: address) }
            XCTAssertNil(asks, address)
            try await signIn(to: session)
            XCTAssertEqual(PhotoBackup.shared.isOn, !ThisDevice.isMac && address == "home.lan")
        }
    }

    func testNothingIsAskedWithoutAReason() async throws {
        // It's the first one
        let nas = FakeNAS.NAS(people: ["abc": FakeNAS.owner, "new": FakeNAS.owner], passwords: ["": "new"])
        FakeNAS.there.value = ["http://home.lan": nas, "http://away.lan": nas]
        let first = FakeApp(for: self), new = await first.opened(at: nil, with: nil)
        try await new.connect(to: "home.lan")
        try await signIn(to: new)
        // Nothing is kept for the one before
        new.ended()
        new.changeServer()
        try await new.connect(to: "away.lan")

        // The NAS says itself that it's the same: the address sends on to one it's known at
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app)
        FakeNAS.there.value["http://home.lan"] = .init(sendsOn: "https://home.lan")
        FakeNAS.there.value["https://home.lan"] = nas
        session.ended()
        session.changeServer()
        try await session.connect(to: "home.lan")
        XCTAssertEqual(session.address, "https://home.lan")
        try await signIn(to: session)
        XCTAssertEqual(PhotoBackup.shared.who, who)
        assertBackupOn()
    }

    /// The app takes itself for signed in and is given the other address, where the NAS says that the session is over. Nobody
    /// has signed out, so nothing is let go of.
    func testASessionThatEndedKeepsWhatWaitsAtTheOtherAddress() async throws {
        let app = FakeApp(for: self), (session, who) = try await keeping(in: app), uploads = Uploads.shared
        addTeardownBlock { @MainActor in
            uploads.stop()
            uploads.forget(who)
        }
        FakeNAS.there.value["http://home.lan"] = nil
        FakeNAS.there.value["http://away.lan"]?.people["abc"] = nil
        app.files.somethingWaits = true
        uploads.send(files: [try app.pick("Lease.pdf")], to: "Documents", with: session)
        for _ in 0..<500 where !uploads.waits { try await Task.sleep(for: .milliseconds(20)) }
        let asks = await doubt { try await session.changeAddress(to: "away.lan") }
        XCTAssertEqual(asks?.about, .sameNAS)
        XCTAssertTrue(asks?.words.hasSuffix("If you sign out, Lease.pdf won't be sent. " + FilesApp.goesWithSigningOut) == true)

        try await session.changeAddress(to: "away.lan", despite: [.sameNAS])
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertEqual(session.address, "http://away.lan")
        XCTAssertEqual(session.notice, "You were signed out. Sign in again.")
        XCTAssertNil(app.keychain.get(Session.tokenKey))
        try await signIn(to: session)
        let gone = await app.timesGone()
        XCTAssertEqual(gone, 0, "What was added in the Files app goes on waiting")
        XCTAssertEqual(PhotoBackup.shared.who, who)
        XCTAssertTrue(uploads.busy, "And so does what was picked")
    }

    /// What was added in the Files app is nowhere else, and at the other address all there was to choose was to delete it or not to
    /// sign in.
    func testItIsAskedWhenOnlyTheFilesAppHasSomethingWaiting() async throws {
        let nas = FakeNAS.NAS(people: ["abc": FakeNAS.owner, "new": FakeNAS.owner], passwords: ["": "new"])
        FakeNAS.there.value = ["http://home.lan": nas, "http://away.lan": nas]
        let app = FakeApp(for: self), session = await app.opened()
        app.files.somethingWaits = true
        session.ended()
        session.changeServer()
        let asks = await doubt { try await session.connect(to: "away.lan") }
        XCTAssertEqual(asks?.about, .sameNAS)
        XCTAssertEqual(asks?.words, "If it is, the app carries on with what hasn't been sent yet. If it's another one, nothing is taken along.")
        try await session.connect(to: "away.lan", despite: [.sameNAS])
        try await signIn(to: session)
        XCTAssertEqual(session.phase, .signedIn)
        let gone = await app.timesGone()
        XCTAssertEqual(gone, 0, "It goes on waiting, and is sent to the new address")
    }

    /// The app had taken one NAS at two addresses for two, and finds out as it's given the other address. A scan that
    /// waits is nowhere else. It's asked whether it's this NAS's, since something is kept there (`TwoEntriesTests`).
    func testScansGoAlongWhenTwoAddressesTurnOutToBeNasby() async throws {
        let app = FakeApp(for: self), home = URL(string: "http://home.lan")!
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner]), "http://away.lan": .init(people: ["abc": FakeNAS.owner])]
        app.defaults.set([home.absoluteString: "A", "http://friend.lan": "C"], forKey: Session.idsKey)
        for who in ["A owner", "A account Kim", "C owner"] { try app.scan(for: who) }
        try app.scans.keep(.init(name: "Draft", who: "A owner", draft: ScanDraft(pages: [.init()])))
        let session = await app.opened(at: "http://away.lan"), mine = session.nasID(for: URL(string: "http://away.lan")!)
        XCTAssertNotEqual(mine, "A")
        XCTAssertEqual(app.scans.all(of: "\(mine) owner", signIn: nil).count, 0, "To the app that's another NAS")

        try await session.changeAddress(to: "home.lan", despite: [.sameNAS])
        XCTAssertEqual(app.scans.all(of: "\(mine) owner", signIn: nil).map(\.name), ["A owner.pdf"])
        XCTAssertEqual(app.scans.drafts(of: "\(mine) owner", signIn: nil).map(\.name), ["Draft"], "One that isn't saved yet, too")
        XCTAssertEqual(app.scans.all(of: "\(mine) account Kim", signIn: nil).map(\.name), ["A account Kim.pdf"])
        XCTAssertEqual(app.scans.all(of: "C owner", signIn: nil).map(\.name), ["C owner.pdf"])
        XCTAssertEqual(session.nasID(for: home), mine)
        XCTAssertEqual(session.nasID(for: URL(string: "http://friend.lan")!), "C")
    }

    /// Two homes can each have a NAS called nas.local. What the app has under the other one's own address stays there,
    /// and a scan for that NAS doesn't go to this one.
    func testAnAddressThatTwoNASesHaveMakesThemNotOne() async throws {
        let app = FakeApp(for: self), nas = FakeNAS.NAS(people: ["abc": FakeNAS.owner])
        FakeNAS.there.value = ["http://theirs.ts.net": nas, "http://nas.local": nas]
        app.defaults.set(["http://nas.local": "mine", "http://mine.ts.net": "mine", "http://theirs.ts.net": "theirs"], forKey: Session.idsKey)
        try app.scan(for: "mine owner")
        let session = await app.opened(at: "http://theirs.ts.net")
        try await session.changeAddress(to: "nas.local", despite: [.otherNAS, .signingOut])
        XCTAssertEqual(session.nasID(for: URL(string: "http://nas.local")!), "theirs")
        XCTAssertEqual(session.nasID(for: URL(string: "http://mine.ts.net")!), "mine")
        XCTAssertEqual(app.scans.all(of: "theirs owner", signIn: nil).count, 0)
        XCTAssertEqual(app.scans.all(of: "mine owner", signIn: nil).count, 1)

        // One NAS after all: no address leads to the scan any more, so it goes along
        FakeNAS.there.value["http://mine.ts.net"] = nas
        try await session.changeAddress(to: "mine.ts.net")
        XCTAssertEqual(app.scans.all(of: "theirs owner", signIn: nil).count, 1)
    }

    /// This iPhone knew its own NAS only as nas.local, and at another home that's another one. A scan went there by itself.
    func testAScanDoesntGoToTheNASOfAnotherHomeByItself() async throws {
        let app = FakeApp(for: self), nas = FakeNAS.NAS(people: ["abc": FakeNAS.owner])
        FakeNAS.there.value = ["http://theirs.ts.net": nas, "http://nas.local": nas]
        app.defaults.set(["http://nas.local": "mine", "http://theirs.ts.net": "theirs"], forKey: Session.idsKey)
        try app.scan(for: "mine owner")
        let session = await app.opened(at: "http://theirs.ts.net")
        try await session.changeAddress(to: "nas.local", despite: [.otherNAS, .signingOut])
        let uploads = Uploads(scans: app.scans, defaults: app.defaults) { "theirs owner" }
        uploads.belong(to: "theirs owner", by: "abc", with: session)
        XCTAssertFalse(uploads.busy)
        XCTAssertEqual(uploads.unsentScans, 1, "It's asked about, for no address leads to its own any more")
    }

    // ---------------------------------------------------------------- a Nasby from before 0.40.0

    private static let tooOld = "This Nasby is too old for this app, which needs 0.40.0 or later. Update Nasby on the NAS."

    /// One that's older isn't gone on with: it's said in words, and where to put it right.
    func testATooOldNASIsNotConnectedTo() async throws {
        FakeNAS.there.value = ["http://home.lan": .init(version: "0.39.9")]
        let app = FakeApp(for: self), session = await app.opened(at: nil, with: nil)
        do {
            try await session.connect(to: "home.lan")
            XCTFail("It was gone on with")
        } catch {
            XCTAssertEqual(error.localizedDescription, Self.tooOld)
        }
        XCTAssertEqual(session.phase, .connect)
        XCTAssertEqual(FakeNAS.asked.value, ["GET http://home.lan/api/health"], "nothing else is asked of it")
    }

    /// The sign-in is kept for when it has been updated, and then the app goes in.
    func testASignInToATooOldNASWaitsForTheUpdate() async throws {
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner], version: "0.39.9")]
        let app = FakeApp(for: self), session = await app.opened()
        XCTAssertEqual(session.phase, .unreachable)
        XCTAssertTrue(session.isTooOld)
        XCTAssertEqual(app.keychain.get(Session.tokenKey), "abc")
        FakeNAS.there.value["http://home.lan"]?.version = "0.40.0"
        await session.check()
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertFalse(session.isTooOld)
    }

    /// Signing out ends the session there all the same: a sign-in doesn't outlive the tap because the NAS is old.
    func testSigningOutOfATooOldNASStillTellsIt() async throws {
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.owner], version: "0.39.9")]
        let app = FakeApp(for: self), session = await app.opened()
        FakeNAS.asked.value = []
        await session.signOut()
        for _ in 0..<50 where !FakeNAS.asked.value.contains("POST http://home.lan/api/logout abc") {
            try await Task.sleep(for: .milliseconds(100))
        }
        XCTAssertTrue(FakeNAS.asked.value.contains("POST http://home.lan/api/logout abc"), "\(FakeNAS.asked.value)")
    }

    /// The page that's shown then doesn't say that it isn't answering: it is.
    func testThePageSaysThatTheNASIsTooOld() {
        let old = ReachView.words(at: "home.lan", isTooOld: true, atHome: true)
        XCTAssertEqual(old.what, "Your Nasby at home.lan is too old for this app.")
        XCTAssertEqual(old.why, "It needs 0.40.0 or later. Update Nasby on the NAS.")
        let gone = ReachView.words(at: "home.lan", isTooOld: false, atHome: false)
        XCTAssertEqual(gone.what, "Your Nasby at home.lan isn't answering.")
        XCTAssertEqual(gone.why, ReachView.causes(atHome: false))
    }

    /// Into a NAS that's too old there's no going: only to what's kept here.
    func testThereIsNoWayIntoATooOldNASButToTheKeptFiles() {
        let kept = "Open the files kept on this \(ThisDevice.name)"
        XCTAssertEqual(ReachView.inAnyway(keeps: false, isTooOld: false), "Open the app anyway")
        XCTAssertEqual(ReachView.inAnyway(keeps: true, isTooOld: false), kept)
        XCTAssertEqual(ReachView.inAnyway(keeps: true, isTooOld: true), kept)
        XCTAssertNil(ReachView.inAnyway(keeps: false, isTooOld: true))
    }
}
