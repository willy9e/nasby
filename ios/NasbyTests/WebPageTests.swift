import XCTest
@testable import Nasby

/// The web app's own pages inside this one. The web view holds the account's session, so what may
/// load in it, and who gets the session, is checked address by address.
final class WebPageTests: XCTestCase {
    private let nas = URL(string: "http://192.168.1.10:8484")!

    private func way(_ address: String, inFrame: Bool = false) throws -> WebPages.Way {
        WebPages.way(to: try XCTUnwrap(URL(string: address), address), on: nas, inFrame: inFrame)
    }

    func testOnlyTheNASsOwnPagesOpenInTheWebView() throws {
        for address in ["http://192.168.1.10:8484/", "http://192.168.1.10:8484/#/settings/cloud", "HTTP://192.168.1.10:8484/?q=1",
                        "http://192.168.1.10:8484/addons/binder/print"] {
            XCTAssertEqual(try way(address), .here, address)
        }
        // Another site, another port on the same box (another program), another scheme, and lookalikes
        for address in ["https://192.168.1.10:8484/", "http://192.168.1.10/", "http://192.168.1.10:8485/", "http://192.168.1.100:8484/",
                        "http://192.168.1.10.example.com:8484/", "http://192.168.1.10:8484@example.com/", "http://example.com:8484/",
                        "http://example.com/#http://192.168.1.10:8484/", "https://takeout.google.com/"] {
            XCTAssertEqual(try way(address), .outside, address)
            XCTAssertEqual(try way(address, inFrame: true), .nowhere, address)      // a frame shows the NAS's own things or nothing
        }
        for address in ["javascript:alert(1)", "data:text/html,hi", "file:///etc/hosts", "nasby://add", "about:blank"] {
            XCTAssertEqual(try way(address), .nowhere, address)
        }
        for address in ["mailto:a@example.com", "tel:5550100", "sms:5550100"] {
            XCTAssertEqual(try way(address), .outside, address)
            XCTAssertEqual(try way(address, inFrame: true), .nowhere, address)
        }
        XCTAssertEqual(try way("http://192.168.1.10:8484/login"), .signIn)
        XCTAssertEqual(try way("nasby-app:print"), .printer)
        XCTAssertEqual(try way("nasby-app:print", inFrame: true), .nowhere)
    }

    /// Somebody's file could be a web page with a script in it. It's saved and previewed, never opened
    /// where it could act as a page of Nasby's.
    func testAFileIsNeverOpenedAsAPage() throws {
        for path in ["/api/file/12", "/api/file/12?download=1", "/api/items/12/versions/3/file", "/api/locked/file?path=a.html",
                     "/api/library/book/4/file/OEBPS/one.xhtml"] {
            XCTAssertEqual(try way("http://192.168.1.10:8484" + path), .file, path)
        }
        XCTAssertEqual(try way("http://192.168.1.10:8484/api/file/12", inFrame: true), .here)       // a PDF in the page's own preview
        XCTAssertEqual(try way("blob:http://192.168.1.10:8484/5c1f"), .file)
        XCTAssertEqual(try way("blob:http://example.com/5c1f"), .nowhere)
    }

    /// What a browser puts among its downloads has somewhere to go in here too: whoever asked for it
    /// is asked where. Anything else is shown.
    func testWhichFilesAreToKeep() throws {
        func keeps(_ address: String, asked: Bool = false) throws -> Bool {
            WebPages.isToKeep(try XCTUnwrap(URL(string: address), address), asked: asked)
        }
        for address in ["blob:http://192.168.1.10:8484/5c1f", "http://192.168.1.10:8484/api/move/file?ticket=a1b2",
                        "http://192.168.1.10:8484/api/file/12?download=true", "http://192.168.1.10:8484/api/locked/file?path=a.pdf&download=true"] {
            XCTAssertTrue(try keeps(address), address)
        }
        for address in ["http://192.168.1.10:8484/api/file/12", "http://192.168.1.10:8484/api/file/12?download=false",
                        "http://192.168.1.10:8484/api/locked/file?path=download%3Dtrue.pdf", "http://192.168.1.10:8484/api/items/12/versions/3/file"] {
            XCTAssertFalse(try keeps(address), address)
            XCTAssertTrue(try keeps(address, asked: true), address)       // its link has "download" on it
        }
        XCTAssertFalse(WebPages.isToKeep(nil, asked: false))
    }

    func testAPasswordIsTypedOutOfSight() {
        XCTAssertTrue(WebPages.wantsPassword("Turn on two-step sign-in\n\nType your Nasby password:"))
        XCTAssertTrue(WebPages.wantsPassword("Password: "))
        for question in ["Album name:", "Tag to add to the selected files:", "Name the playlist", "Rename “passwords.txt” to", ""] {
            XCTAssertFalse(WebPages.wantsPassword(question), question)
        }
    }

    func testTheSessionIsForTheNASsOwnHostAndOutOfReachOfScripts() throws {
        let cookie = try XCTUnwrap(WebPages.cookies(token: "abc-DEF_123", for: nas).first)
        XCTAssertEqual(cookie.name, NasbyClient.cookieName)
        XCTAssertEqual(cookie.value, "abc-DEF_123")
        XCTAssertEqual(cookie.domain, "192.168.1.10")       // no dot in front: this host, and none under it
        XCTAssertTrue(cookie.isHTTPOnly)
        XCTAssertFalse(cookie.isSecure)
        XCTAssertEqual(cookie.sameSitePolicy, .sameSiteStrict)
        XCTAssertTrue(try XCTUnwrap(WebPages.cookies(token: "abc", for: URL(string: "https://nas.example.ts.net")!).first).isSecure)
        // Nothing but a token the NAS makes gets into the cookie's line
        for token in ["", "a b", "a; Domain=example.com", "a\r\nSet-Cookie: x=y", "a,b", "é", "a=b"] {
            XCTAssertEqual(WebPages.cookies(token: token, for: nas), [], token)
        }
    }

    /// The page is handed how to look, and that the app asks an owner for a name itself. Nothing else: names and numbers written here.
    func testWhatThePageIsTold() {
        let script = WebPages.Look(mode: .dark, pick: 0x8b7cf6, letters: 900).script
        XCTAssertTrue(script.contains(#"mode = "dark""#))
        XCTAssertTrue(script.contains("var by = 160 / 100"))           // the largest its rows of buttons can take
        XCTAssertTrue(WebPages.Look(mode: .light, pick: 0, letters: 82).script.contains("var by = 100 / 100"))
        XCTAssertFalse(script.contains("_session"))
        XCTAssertEqual(script.matches(of: /(\w+)Storage\.setItem\("([^"]+)"/).map { "\($0.1) \($0.2)" },
                       ["nasby", Before.storage].flatMap {        // the second for a NAS from before the rename
                           ["local \($0).mode", "local \($0).accent", "local \($0).accentCss", "session \($0).profileLater"]
                       })
        XCTAssertEqual(WebPages.printing, "window.print=function(){location.href='nasby-app:print'}")
    }

    /// A file of the web app that's in this checkout, for what the app counts on there. A test on a real iPhone has none.
    private func web(_ file: String) throws -> String {
        let top = (0..<3).reduce(URL(filePath: #filePath)) { at, _ in at.deletingLastPathComponent() }
        guard let text = try? String(contentsOf: top.appending(path: "app/web/src/\(file)"), encoding: .utf8) else { throw XCTSkip("The web app isn't here") }
        return text
    }

    /// What there is to read on a page in the web view that the app makes, with all it puts there. The page stands in for one of the NAS's,
    /// which is never asked for: the session it would be asked with is gone by then.
    @MainActor private func words(on html: String) async throws -> [String] {
        let page = WebPages.Shown()
        defer { page.close() }
        page.open("remote", title: "Remote access", in: Session(signedInTo: NasbyClient(base: nas, token: "abc")), look: .init(mode: .dark, pick: 0x8b7cf6, letters: 100))
        let view = try XCTUnwrap(page.web)
        view.frame = CGRect(x: 0, y: 0, width: 400, height: 800)
        view.loadHTMLString("<!DOCTYPE html><div id=\"view\">\(html)</div>", baseURL: nas.appending(path: "/"))
        for _ in 0..<400 where page.stage != .shown { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(page.stage, .shown)
        let text = try await view.evaluateJavaScript("document.body.innerText") as? String
        return try XCTUnwrap(text).split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }

    /// An owner without a name is asked for one by the app, and may put that off until the next sign-in. The web app asks the same in front of
    /// every page of its own, unless it finds that it was put off: here by the two lines it goes by.
    @MainActor
    func testTheWebAppDoesntAskForAnOwnersNameInHere() async throws {
        let own = try web("profile.ts").split(separator: "\n").filter { $0.hasPrefix("const LATER") || $0.hasPrefix("const later") }.joined(separator: "\n")
        let words = try await words(on: "<script>\(own)\ndocument.write(later() ? '<h2>Remote access</h2>' : '<form>Finish your account</form>')</script>")
        XCTAssertEqual(words, ["Remote access"], own)
    }

    /// The web app keeps three colors for each of light and dark since Nasby 0.23.18, and kept one before.
    func testTheColorsArePutAsTheNASsWebAppKeepsThem() {
        let new = WebPages.Look(mode: .dark, pick: 0xff0000, letters: 100).script
        XCTAssertTrue(new.contains(##"{ light: { fill: "#FF0000", ink: "#0D0D0F", text: "#D10000" }, dark: { fill: "#FF0000", ink: "#0D0D0F", text: "#FF4242" } }"##))
        XCTAssertTrue(new.contains(#"setItem("nasby.accentCss", JSON.stringify(accent))"#))
        let old = WebPages.Look(mode: .dark, pick: 0xff0000, letters: 100, tames: true).script
        XCTAssertTrue(old.contains(##"{ light: { fill: "#9C4439", ink: "#FFFFFF", text: "#9C4439" }, dark: { fill: "#FB998A", ink: "#0D0D0F", text: "#FB998A" } }"##))
        XCTAssertTrue(old.contains(#"setItem("nasby.accentCss", JSON.stringify({ light: accent.light.text, dark: accent.dark.text }))"#))
        for script in [new, old] {
            XCTAssertTrue(script.contains(##"setItem("nasby.accent", "#FF0000")"##))
            for name in ["--accent", "--fill", "--accent-ink"] { XCTAssertTrue(script.contains(#"setProperty("\#(name)""#), name) }
        }
    }

    /// What the app has a page of its own for, or what can't work in here, isn't on the web's page.
    func testWhatIsLeftOutOfAPage() {
        let script = WebPages.Look(mode: .dark, pick: 0x8b7cf6, letters: 100).script
        for part in ["#ws-password,", "#ws-passkeys,", ##".setjump a[href="#/settings/password"]"##, #".toolbar [onclick="history.back()"]"#] {
            XCTAssertTrue(script.contains(part), part)
        }
        // The styles stand between two backticks: a third would end them half way
        XCTAssertEqual(script.count { $0 == "`" }, 2)
    }

    /// The password and the passkeys are the app's own to show, wherever the web app has them. What stands beside them stays.
    @MainActor
    func testTheWebsPasswordAndPasskeysAreLeftOut() async throws {
        // Since 0.29.0 they're two rows of the card about oneself on the Accounts page
        let page = try web("accounts-page.ts")
        for part in [#"id="youbox""#, #"<div class="acrow">"#, #"row("Password", "", `<button class="sm" data-act="mePw">"#, #"data-act="meKeys">Manage</button>"#] {
            XCTAssertTrue(page.contains(part), part)
        }
        func row(_ name: String, _ act: String, _ button: String) -> String {
            #"<div class="acrow"><div class="grow">\#(name)</div><button class="sm" data-act="\#(act)">\#(button)</button></div>"#
        }
        var words = try await words(on: #"<section class="card youcard" id="youbox">"# + row("Password", "mePw", "Change") + row("Two-step sign-in", "me2fa", "Turn on")
                                    + row("Passkeys", "meKeys", "Manage") + row("Where you're signed in", "meSignins", "See all") + "</section>")
        XCTAssertEqual(words, ["Two-step sign-in", "Turn on", "Where you're signed in", "See all"])
        // Before that each was a part of the Security page, with a link to it at the top
        let parts = ["password": "Password", "twofa": "Two-step sign-in", "passkeys": "Passkeys"].sorted { $0.key < $1.key }
        words = try await self.words(on: #"<div class="setjump">"# + parts.map { ##"<a href="#/settings/\##($0)">\##($1)</a>"## }.joined() + "</div>"
                                     + parts.map { #"<section class="wsec" id="ws-\#($0)"><h3>\#($1)</h3></section>"# }.joined())
        XCTAssertEqual(words, ["Two-step sign-in", "Two-step sign-in"])
    }

    func testAnAccountTheWebAppSendsHomeIsToldSo() {
        XCTAssertTrue(WebPages.wasSentAway(from: "properties", to: "/home"))
        XCTAssertTrue(WebPages.wasSentAway(from: "settings/cloud", to: "/browse"))
        XCTAssertFalse(WebPages.wasSentAway(from: "properties", to: "/properties/3"))
        XCTAssertFalse(WebPages.wasSentAway(from: "home", to: "/home"))
        XCTAssertFalse(WebPages.wasSentAway(from: "properties", to: nil))
    }

    // ---------------------------------------------------------------- the add-ons' pages

    private func config(addons: String, me: String = #"{"name":"Sam","role":"owner","owner":true,"folders":[]}"#) throws -> ServerConfig {
        try NasbyClient.decoder.decode(ServerConfig.self, from: Data(#"""
        {"version":"0.23.4","me":\#(me),"immich":false,"inbox":"Inbox","categories":[],"thumb_exts":[],"music_menu":true,"library_menu":false\#(addons)}
        """#.utf8))
    }

    func testTheMenuHasThePagesOfTheAddonsThatAreOn() throws {
        let some = try config(addons: #","addons":[{"id":"rentals","name":"Rentals","version":"3"},{"id":"docedit","name":"Document editor"},{"id":"new-one"}]"#)
        XCTAssertEqual(WebPages.entries(on: some).map(\.title), ["Properties", "Bank"])
        XCTAssertFalse(some.has(addon: "ai"))
        XCTAssertFalse(Page.ask.isOffered(by: some))                 // Ask comes with the AI add-on
        XCTAssertFalse(Page.library.isOffered(by: some))             // taken out of the menu by the owner
        XCTAssertTrue(Page.music.isOffered(by: some))
        XCTAssertEqual(ShortcutsView.missing(.ask, some), "Needs the AI add-on")

        let withAI = try config(addons: #","addons":[{"id":"ai"}]"#)
        XCTAssertTrue(Page.ask.isOffered(by: withAI))
        XCTAssertEqual(WebPages.entries(on: withAI).map(\.route), ["ai"])
        XCTAssertNil(ShortcutsView.missing(.ask, withAI))
        // From before there were add-ons, and before the NAS has said anything
        XCTAssertTrue(Page.ask.isOffered(by: try config(addons: "")))
        XCTAssertTrue(Page.ask.isOffered(by: nil))
        // An account kept to a folder, whatever is on
        let kept = try config(addons: #","addons":[{"id":"ai"}]"#, me: #"{"name":"Kit","role":"editor","owner":false,"folders":["Photos"]}"#)
        XCTAssertFalse(Page.ask.isOffered(by: kept))
        XCTAssertEqual(ShortcutsView.missing(.ask, kept), "Not for this account")
        XCTAssertFalse(Page.addons.isOffered(by: kept))
    }

    /// An add-on newer than this app: its menu entries are read out of its code as words.
    func testAnUnknownAddonsPagesAreReadFromItsCode() {
        let code = #"var a={nav:[["garden","Garden","leaf"],["beds","Beds"]],roles:{viewer:["garden"],editor:["garden","beds"]},pages:{}};"#
        let entries = WebPages.entries(in: code)
        XCTAssertEqual(entries.map(\.route), ["garden", "beds"])
        XCTAssertEqual(entries.map(\.title), ["Garden", "Beds"])
        XCTAssertEqual(entries.first?.roles, ["viewer", "editor"])
        XCTAssertEqual(entries.last?.roles, ["editor"])
        XCTAssertEqual(WebPages.entries(in: "nav:[[evil(),'x']]"), [])
        XCTAssertEqual(WebPages.entries(in: #"nav:[["../../x","Out","x"],["//example.com","Out","x"]]"#), [])
        XCTAssertEqual(WebPages.entries(in: ""), [])
    }

    /// What an entry of Coming up opens: a file itself, an add-on's entry its page, for whom the web app shows one.
    func testWhereAnEntryOfComingUpLeads() throws {
        struct Rows: Decodable { var rows: [DueEntry] }
        let due = try NasbyClient.decoder.decode(Rows.self, from: Data(#"""
        {"rows":[{"id":12,"name":"passport.pdf","path":"Documents/passport.pdf","expires":"2027-03-01","source":"document","what":"passport","label":"Expires"},
                 {"name":"Boiler","path":"","expires":"2027-04-01","source":"inventory","what":"warranty","label":"Warranty ends","link":"#/inventory/3"}]}
        """#.utf8)).rows
        func nas(_ version: String) throws -> ServerConfig {
            try NasbyClient.decode(Data(#"{"version": "\#(version)", "me": {"name": "Ann", "role": "editor", "owner": false}, "immich": false, "inbox": "", "categories": [], "thumb_exts": []}"#.utf8))
        }
        let old = try nas("0.26.0"), new = try nas(ServerConfig.repairs), owner = Me(name: "Sam", role: "owner", owner: true)
        guard case .file(let file) = DuePieces.opens(due[0], to: old.me, on: old) else { return XCTFail("a file opens itself") }
        XCTAssertEqual(file.id, 12)
        guard case .page(let route) = DuePieces.opens(due[1], to: owner, on: old) else { return XCTFail("an add-on's entry opens its page") }
        XCTAssertEqual(route, .web(route: "inventory/3", title: "Boiler"))
        guard case .nowhere = DuePieces.opens(due[1], to: old.me, on: old) else { return XCTFail("the web app would send this account home") }
        guard case .page = DuePieces.opens(due[1], to: new.me, on: new) else { return XCTFail("the newer one lets it in") }
        // Not to every add-on's page: some stay the owner's
        for (route, open) in [("recipes/12", true), ("upkeep", true), ("upkeep?done=1", true), ("properties/3", true), ("subscriptions", false), ("family/4", false), ("business", false), ("remote", false), ("", false)] {
            XCTAssertEqual(WebPages.isOpen(route, to: new.me, on: new), open, route)
            XCTAssertFalse(WebPages.isOpen(route, to: old.me, on: old), route)
            XCTAssertTrue(WebPages.isOpen(route, to: owner, on: old), route)
        }
    }
}
