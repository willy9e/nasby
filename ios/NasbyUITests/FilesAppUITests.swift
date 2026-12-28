import XCTest

/// Apple's Files app with a real Nasby in it, as a Contributor finds it: somebody who adds files everywhere, and changes none but those in
/// their private folder. The NAS is asked what has come of it. NASBY_TEST_URL says where that Nasby is (dev/test_server.py).
@MainActor
final class FilesAppUITests: XCTestCase {
    private let files = XCUIApplication(bundleIdentifier: "com.apple.DocumentsApp")
    private let tag = String(Int.random(in: 100_000...999_999))
    private var who: String { "files-\(tag)" }
    private var house: String { "House \(tag)" }
    private var own: String { "Users/\(who)" }

    private static let changes: Set = ["Rename", "Move", "Delete", "Delete Now"]

    /// Files makes "untitled folder", and lets somebody type then. In House that would be its name for good, so the NAS gets it once it
    /// has another, or when nobody gives it one for a while (`FoldersUnnamed`). A folder from elsewhere has its name.
    func testANewFolderInHouseGetsItsNameFirst() async throws {
        try await inFiles { nas in
            try await open(house)
            let ofFile = try await hold("a \(tag)", "house-file")
            XCTAssertTrue(ofFile.contains("Copy") && ofFile.isDisjoint(with: Self.changes), "\(ofFile)")
            try await letGo()
            let ofFolder = try await hold("Plans", "house-folder")
            XCTAssertTrue(ofFolder.contains("Copy") && ofFolder.isDisjoint(with: Self.changes), "\(ofFolder)")
            try await press(word("Copy"), "Copy")

            try await newFolder()
            files.typeText("Paris")
            try await Task.sleep(for: .seconds(3))
            var there = try await nas.names(in: house)
            XCTAssertEqual(there.folders, ["Plans"], "nobody has said yet what it's called")
            files.typeText("\n")
            picture("house-named")
            var came = await nas.has(["Paris"], in: house, within: 20)
            XCTAssertTrue(came)
            there = try await nas.names(in: house)
            XCTAssertEqual(there.folders, ["Paris", "Plans"])
            XCTAssertTrue(item("Paris").exists)
            XCTAssertFalse(item("untitled folder").exists)

            // Left as it is, and something is put into it at once
            try await newFolder()
            files.typeText("\n")
            picture("house-unnamed")
            there = try await nas.names(in: house)
            XCTAssertEqual(there.folders, ["Paris", "Plans"])
            try await enter("untitled folder")
            try await here("(Paste)", "house-into-unnamed")
            came = await nas.has(["Plans \(tag).txt"], in: "\(house)/untitled folder/Plans", within: 60)
            XCTAssertTrue(came, "it went for good, or what's in it did")

            // One with folders in it doesn't wait, nor do they
            try await open("Users", who)
            _ = try await hold("Trip", "own-folder")
            try await press(word("Copy"), "Copy")
            try await open(house)
            try await here("(Paste)", "house-paste")
            for (folder, name) in [("Trip", "Trip"), ("Trip/Day 1", "Day 1"), ("Trip/Day 1/Evening", "Evening")] {
                came = await nas.has(["\(name) \(tag).txt"], in: "\(house)/\(folder)", within: 20)
                XCTAssertTrue(came, folder)
            }
            picture("house-pasted")
        }
    }

    /// Signing out takes the place out of Files, with all in it that hasn't been sent. A folder that waits for its name counts for iOS as one
    /// that isn't to be sent, and so does what's in it.
    func testSigningOutKnowsOfAFolderWithoutAName() async throws {
        try await inFiles { nas in
            try await fillUnnamed()
            let isWarned = askToSignOut(XCUIApplication()), came = await nas.has(["Plans \(tag).txt"], in: "\(house)/untitled folder/Plans", within: 1)
            picture("sign-out")
            XCTAssertTrue(isWarned || came, "it would be gone, and nobody has said so")
        }
    }

    /// Somebody leaves Files right after that. iOS puts the extension to sleep then, and neither Files nor Nasby is opened again.
    func testAFolderWithoutANameArrivesWithFilesPutAway() async throws {
        try await inFiles { nas in
            try await fillUnnamed()
            XCUIDevice.shared.press(.home)
            let came = await nas.has(["Plans \(tag).txt"], in: "\(house)/untitled folder/Plans", within: 60)
            XCTAssertTrue(came)
        }
    }

    /// There they can give a folder another name whenever they like, so all of it goes at once, as it always has. Only moving isn't
    /// offered (`Me.filesPowers`).
    func testInThePrivateFolderNothingWaits() async throws {
        try await inFiles { nas in
            try await open(house)
            _ = try await hold("Plans", "house-folder")
            try await press(word("Copy"), "Copy")
            try await open("Users", who)
            for (name, kept) in [("b \(tag)", "own-file"), ("Trip", "own-folder")] {
                let offered = try await hold(name, kept)
                XCTAssertEqual(offered.intersection(Self.changes), ["Rename", "Delete Now"], name)
                try await letGo()
            }
            try await here("(Paste)", "own-paste")
            var came = await nas.has(["Plans \(tag).txt"], in: "\(own)/Plans", within: 20)
            XCTAssertTrue(came)

            try await newFolder()
            files.typeText("Rome\n")
            came = await nas.has(["Rome"], in: own, within: 20)
            XCTAssertTrue(came)
            var there = try await nas.names(in: own)
            XCTAssertEqual(there.folders, ["Plans", "Rome", "Trip"])
            try await newFolder()
            files.typeText("\n")
            came = await nas.has(["untitled folder"], in: own, within: 20)
            XCTAssertTrue(came)
            there = try await nas.names(in: own)
            XCTAssertEqual(there.folders, ["Plans", "Rome", "Trip", "untitled folder"])
            picture("own-new-folders")
        }
    }

    // ---------------------------------------------------------------- in Files

    private struct Lost: Error { var what: String }

    private func lost(_ what: String) -> Lost {
        picture("lost")
        return Lost(what: what)
    }

    private func item(_ name: String) -> XCUIElement { files.cells.matching(NSPredicate(format: "label BEGINSWITH %@", name)).firstMatch }

    /// One in a menu.
    private func word(_ name: String) -> XCUIElement { files.buttons.matching(NSPredicate(format: "label == %@", name)).firstMatch }

    private func press(_ one: XCUIElement, _ name: String, for seconds: Double = 0) async throws {
        guard one.waitForExistence(timeout: 20) else { throw lost(name) }
        seconds > 0 ? one.press(forDuration: seconds) : one.tap()
        try await Task.sleep(for: .seconds(1.5))
    }

    /// The page of a folder of the app that's tried here. A simulator can have another copy of it, and Files lists both as "Nasby".
    private func page(_ folder: String) -> XCUIElement {
        let ours = Bundle(for: Self.self).bundleIdentifier?.replacingOccurrences(of: ".uitests", with: ".files/nasby") ?? ""
        return files.otherElements["DOC.browsingRoot Source: \(ours), Title: \(folder)"].firstMatch
    }

    /// From the list of places down to a folder. Files opens where it was the last time.
    private func open(_ folders: String...) async throws {
        let places = files.cells.matching(identifier: "DOC.sidebar.item.Nasby")
        for n in 0..<3 where n == 0 || !page("Nasby").exists {
            for _ in 0..<6 where !(places.firstMatch.exists && places.firstMatch.isHittable) {
                try await press(files.tabBars.buttons["Browse"].firstMatch, "Browse")
            }
            try await press(places.element(boundBy: n), "Nasby")
            // iOS asks that once for each place
            if files.alerts.buttons["Turn On"].exists { try await press(files.alerts.buttons["Turn On"], "Turn On") }
            _ = page("Nasby").waitForExistence(timeout: 5)
        }
        for folder in folders {
            let one = item(folder), list = files.collectionViews["File View"].firstMatch
            guard list.waitForExistence(timeout: 20) else { throw lost("what's in the folder above \(folder)") }
            list.swipeDown()
            _ = one.waitForExistence(timeout: 12)
            // Between the search field and the tab bar
            for _ in 0..<6 where !(one.exists && one.isHittable && one.frame.minY > 160 && one.frame.maxY < 740) {
                list.swipeUp()
                try await Task.sleep(for: .seconds(1))
            }
            try await enter(folder)
        }
    }

    private func enter(_ folder: String) async throws {
        try await press(item(folder), folder)
        guard page(folder).waitForExistence(timeout: 20) else { throw lost("the page of \(folder)") }
    }

    /// What's offered for something.
    private func hold(_ name: String, _ kept: String) async throws -> Set<String> {
        try await press(item(name), name, for: 1.3)
        picture(kept)
        return Set(files.collectionViews.buttons.allElementsBoundByIndex.map(\.label))
    }

    private func letGo() async throws {
        files.coordinate(withNormalizedOffset: CGVector(dx: 0.03, dy: 0.6)).tap()
        try await Task.sleep(for: .seconds(1.5))
    }

    /// Something from the menu of the folder that's open: iOS has it where there's nothing.
    private func here(_ name: String, _ kept: String? = nil) async throws {
        files.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.74)).press(forDuration: 1.3)
        try await Task.sleep(for: .seconds(1.5))
        kept.map { picture($0) }
        try await press(word(name), name)
    }

    /// Up to where its name can be typed.
    private func newFolder() async throws {
        try await here("New Folder")
        guard files.textViews["DOC.inlineRenameField"].firstMatch.waitForExistence(timeout: 20) else { throw lost("where a new folder's name is typed") }
    }

    /// A new folder in House that nobody names, and something in it.
    private func fillUnnamed() async throws {
        try await open(house)
        _ = try await hold("Plans", "house-folder")
        try await press(word("Copy"), "Copy")
        try await newFolder()
        files.typeText("\n")
        try await enter("untitled folder")
        try await here("(Paste)", "house-into-unnamed")
    }

    private func picture(_ name: String) {
        let one = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        (one.name, one.lifetime) = (name, .keepAlways)
        add(one)
    }

    // ---------------------------------------------------------------- in the app

    /// Signs in as the Contributor, which puts the NAS in Files, and out again however far it gets there.
    private func inFiles(_ what: (Owner) async throws -> Void) async throws {
        let nas = try await owner(), app = XCUIApplication()
        try await signIn(app, at: nas)
        files.launch()
        try await Task.sleep(for: .seconds(2))
        do {
            try await what(nas)
        } catch {
            signOut(app)
            throw error
        }
        signOut(app)
    }

    private func signIn(_ app: XCUIApplication, at nas: Owner) async throws {
        app.launchArguments = ["-reset"]
        app.launch()
        let address = app.textFields["address"], name = app.textFields["name"], password = app.secureTextFields["password"], home = app.buttons["tab-home"]
        for (field, text) in [(address, "\(nas.base.absoluteString)\n"), (name, who)] {
            XCTAssertTrue(field.waitForExistence(timeout: 30))
            // The one from the last time is in there
            // The page may still be sliding in, and a tap then lands beside it
            for _ in 0..<6 {
                field.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.5)).tap()
                try await Task.sleep(for: .milliseconds(500))
                if field.value(forKey: "hasKeyboardFocus") as? Bool == true { break }
            }
            field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 60))
            field.typeText(text)
        }
        password.tap()
        password.typeText("\(secret)\n")
        for _ in 0..<60 where !home.exists {
            // What a broken-off run has left waiting in Files goes
            let anyway = app.alerts.buttons["Sign in anyway"]
            if anyway.exists { anyway.tap() }
            try await Task.sleep(for: .milliseconds(500))
        }
        guard home.exists else { throw lost("Home") }
        keepNoPassword(app)
    }

    /// iOS offers to save it, a moment after somebody has signed in or when the app is on the screen again.
    private func keepNoPassword(_ app: XCUIApplication) {
        let no = app.sheets.buttons["Not Now"].firstMatch
        if no.waitForExistence(timeout: 4) { no.tap() }
    }

    private func signOut(_ app: XCUIApplication) {
        app.activate()
        let sure = app.sheets.buttons["Sign out"].firstMatch
        if !sure.exists { _ = askToSignOut(app) }
        sure.tap()
        XCTAssertTrue(app.textFields["name"].waitForExistence(timeout: 20))
    }

    /// Up to the question. Answers whether that says that something added in Files may be lost.
    private func askToSignOut(_ app: XCUIApplication) -> Bool {
        app.activate()
        keepNoPassword(app)
        app.buttons["settings"].firstMatch.tap()
        let out = app.buttons["Sign out"].firstMatch
        // It's the last row, which the list only makes once it's scrolled to
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 20))
        for _ in 0..<6 where !(out.exists && out.isHittable) { app.swipeUp() }
        XCTAssertTrue(out.waitForExistence(timeout: 20))
        out.tap()
        XCTAssertTrue(app.sheets.buttons["Sign out"].firstMatch.waitForExistence(timeout: 20))
        return app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "added in the Files app may still be waiting")).firstMatch.exists
    }

    // ---------------------------------------------------------------- on the NAS

    /// Made up, for an account that's gone when the test is over.
    private let secret = "Aa1-\(UUID().uuidString)"

    /// The NAS as its owner has it, with a Contributor, a House for everybody, and something in there and in the private folder. All of it
    /// goes again, however far the test gets.
    private func owner() async throws -> Owner {
        guard let there = ProcessInfo.processInfo.environment["NASBY_TEST_URL"], let base = URL(string: there) else {
            throw XCTSkip("Set NASBY_TEST_URL to try this with a real Nasby")
        }
        let nas = Owner(base: base)
        try await nas.ask("/api/login", ["password": "Correct-Horse-42-Battery"])          // the test server's own
        addTeardownBlock { [who, house, own, tag] in await nas.clear(who, [house, own], tag) }
        try await nas.ask("/api/fs/folder", ["path": "", "name": house])
        try await nas.ask("/api/accounts", ["name": who, "password": secret, "level": "contributor", "rights": ["add", "ask"], "folders": [String](), "everything": true])
        try await nas.put("a \(tag).txt", in: house)
        try await nas.put("b \(tag).txt", in: own)
        for (above, name) in [(house, "Plans"), (own, "Trip"), ("\(own)/Trip", "Day 1"), ("\(own)/Trip/Day 1", "Evening")] {
            try await nas.ask("/api/fs/folder", ["path": above, "name": name])
            try await nas.put("\(name) \(tag).txt", in: "\(above)/\(name)")
        }
        return nas
    }
}

/// The NAS, asked by its owner. Not on the main actor: a step in Files that fails ends the test there and then, and what the test has
/// left to do it does with that one held up.
private struct Owner: Sendable {
    let base: URL
    /// Keeps the sign-in's cookie for as long as this takes, and writes nothing down.
    let line = URLSession(configuration: .ephemeral)

    struct Refused: Error { var status: Int, words: String }

    @discardableResult
    func ask(_ path: String, _ body: [String: any Sendable]? = nil, _ query: [String: String] = [:], method: String? = nil, data: Data? = nil) async throws -> Data {
        var url = URLComponents(url: base.appendingPathComponent(path), resolvingAgainstBaseURL: false)!
        if !query.isEmpty { url.queryItems = query.map { URLQueryItem(name: $0.key, value: $0.value) } }
        var request = URLRequest(url: url.url!)
        request.httpMethod = method ?? (body == nil && data == nil ? "GET" : "POST")
        request.httpBody = try body.map { try JSONSerialization.data(withJSONObject: $0) } ?? data
        request.setValue(body == nil ? "application/octet-stream" : "application/json", forHTTPHeaderField: "Content-Type")
        let (said, reply) = try await line.data(for: request)
        let status = (reply as? HTTPURLResponse)?.statusCode ?? 0
        guard status == 200 else { throw Refused(status: status, words: String(decoding: said, as: UTF8.self)) }
        return said
    }

    private func list(_ said: Data, _ key: String? = nil) -> [[String: Any]] {
        let all = try? JSONSerialization.jsonObject(with: said)
        return (key.map { (all as? [String: Any])?[$0] } ?? all) as? [[String: Any]] ?? []
    }

    func put(_ name: String, in folder: String) async throws {
        try await ask("/api/fs/upload", nil, ["path": folder, "name": name], data: Data("made up".utf8))
    }

    /// The names of what's in a folder.
    func names(in folder: String) async throws -> (folders: [String], files: [String]) {
        let there = try await ask("/api/browse", nil, ["path": folder])
        func names(_ key: String) -> [String] { list(there, key).compactMap { $0["name"] as? String }.sorted() }
        return (names("folders"), names("files"))
    }

    /// Whether these come to be in a folder.
    func has(_ names: Set<String>, in folder: String, within seconds: Double) async -> Bool {
        let start = Date.now
        repeat {
            if let there = try? await self.names(in: folder), names.isSubset(of: there.folders + there.files) { return true }
            try? await Task.sleep(for: .milliseconds(500))
        } while Date.now.timeIntervalSince(start) < seconds
        return false
    }

    /// Takes the account away, and the folders, and what's left of them in the Trash.
    func clear(_ who: String, _ folders: [String], _ tag: String) async {
        for account in list((try? await ask("/api/accounts")) ?? Data()) where account["name"] as? String == who {
            if let id = account["id"] as? Int { _ = try? await ask("/api/accounts/\(id)", method: "DELETE") }
        }
        _ = try? await ask("/api/fs/trash", ["folders": folders])
        let mine = list((try? await ask("/api/trash")) ?? Data(), "items").compactMap { $0["path"] as? String }.filter { $0.contains(tag) }
        if !mine.isEmpty { _ = try? await ask("/api/trash/delete", ["paths": mine]) }
        _ = try? await ask("/api/logout", [:])
    }
}
