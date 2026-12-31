import CryptoKit
import XCTest

/// The doors of a real Nasby that dev/test_server.py has started, and behind them one's own account and other people's, with a picture of every page.
/// NASBY_TEST_URL says where it is. Started with NO_PASSWORD=1 nobody has set it up yet, with PEOPLE=1 there are Sam, Alex, Kim and Mira, and
/// without either its owner has no name yet: a test skips where there's nothing left for it to try.
///
/// Others may use the same NAS. So:
/// - A test that changes it for good, or would when it ends halfway, asks `mayChange` first. It runs only with NASBY_TEST_MAY_CHANGE=1. What two of
///   them say of the owner stays until the NAS is started again: Xcode runs the tests by their names, so those that need it as it was come first.
/// - Whoever signed in signs out at the end, in every look. A session and a key for the share sheet would stay there otherwise, and the NAS takes
///   20 of those keys for an account. What a test needs the NAS to be like it asks before (`needs`), so that none skips once it's signed in.
@MainActor
final class AccountsUITests: XCTestCase {
    private var device: String { UIDevice.current.userInterfaceIdiom == .pad ? "iPad" : "iPhone" }
    private let password = "Correct-Horse-42-Battery", peoples = "Paper-Lantern-58-Harbor"      // the test server's own
    private static let fromIOS = "GenerateStrongPasswordButton"     // iOS's own, which takes the password it has to offer
    private static let passkeys = "Passkeys, Opens in your browser"

    override func setUp() async throws { continueAfterFailure = false }
    // Not an async one: after a failure it's called from within the test, which still has the main actor. Each would wait for the other, and no other test would run
    nonisolated override func tearDown() { MainActor.assumeIsolated { XCUIDevice.shared.orientation = .portrait } }

    // ---------------------------------------------------------------- a Nasby nobody has set up yet

    /// Every way it can look. Nothing is sent, so this can be run again and again.
    func testTheFirstPageInEveryLook() throws {
        for look in Look.allCases {
            let app = try connected(look)
            guard app.textFields["profileName"].waitForExistence(timeout: 20) else { throw XCTSkip("Somebody has set this one up already") }
            picture("first-page-\(look)")
            typeIn("Zoë van Dam", "profileName", of: app)
            XCTAssertEqual(app.textFields["profileLogin"].value as? String, "zoe")
            picture("first-page-\(look)-suggested")
            XCTAssertTrue(reaches(app.buttons["createPassword"], in: app), "The button can't be reached")
            picture("first-page-\(look)-end")
        }
    }

    /// iOS has a strong password to offer there, in the place of the keyboard. It goes into both fields. Nothing is sent here either.
    func testAPasswordFromIOSFillsBothFields() throws {
        let app = try connected()
        guard app.textFields["profileName"].waitForExistence(timeout: 20) else { throw XCTSkip("Somebody has set this one up already") }
        typeIn("Zoë van Dam", "profileName", of: app)
        app.secureTextFields["newPassword"].tap()
        guard offersPassword(app) else { throw XCTSkip("This iPhone has none to offer") }
        picture("password-from-ios-offered")
        app.buttons[Self.fromIOS].tap()
        XCTAssertTrue(app.staticTexts["Looks good"].waitForExistence(timeout: 10))
        XCTAssertEqual(app.secureTextFields["newPassword"].value as? String, app.secureTextFields["newPasswordAgain"].value as? String)
        XCTAssertTrue(reaches(app.buttons["createPassword"], in: app))
        XCTAssertTrue(app.buttons["createPassword"].isEnabled)
        picture("password-from-ios-filled-in")
    }

    /// Set up, straight into the app, and signed in to again with the name that was suggested.
    func testTheFirstPageSetsItUp() throws {
        try mayChange()
        let app = try connected()
        guard app.textFields["profileName"].waitForExistence(timeout: 20) else { throw XCTSkip("Somebody has set this one up already") }
        typeIn("Zoë van Dam", "profileName", of: app)
        XCTAssertEqual(app.textFields["profileLogin"].value as? String, "zoe")
        for name in ["newPassword", "newPasswordAgain"] {
            XCTAssertTrue(reaches(app.secureTextFields[name], in: app))
            app.secureTextFields[name].tap()
            // It's offered at both. Until it's closed there's no keyboard, and what's typed all the same goes wrong in both
            if offersPassword(app) { app.buttons["xmark"].tap() }
            typeIn(password, name, of: app)
            XCTAssertTrue(app.staticTexts["Looks good"].waitForExistence(timeout: 5))
        }
        picture("set-up-filled-in")
        app.typeText("\n")
        XCTAssertTrue(isHome(app))
        turnDownSaving(app)
        XCTAssertFalse(app.buttons["saveProfile"].exists, "It has just been said")
        picture("set-up-in")

        signOut(app)
        XCTAssertTrue(app.textFields["name"].waitForExistence(timeout: 20))
        XCTAssertEqual(app.textFields["name"].value as? String, "zoe")
        picture("door-name-filled-in")
        typeIn(password, "password", of: app)
        app.buttons["signin"].tap()
        XCTAssertTrue(isHome(app))
        turnDownSaving(app)
        XCTAssertFalse(app.buttons["saveProfile"].exists)
        signOut(app)
    }

    // ---------------------------------------------------------------- one whose owner has no name yet

    /// Every way the question can look, with what the NAS says to an empty name, and put off. It's still to be answered after this.
    func testTheQuestionInEveryLook() async throws {
        try await needs(named: false)
        for look in Look.allCases {
            let app = try connected(look)
            try signIn(app)
            XCTAssertTrue(app.buttons["saveProfile"].waitForExistence(timeout: 20))
            XCTAssertFalse(app.buttons["tab-home"].exists)
            XCTAssertFalse(app.buttons["continueForNow"].exists)
            XCTAssertEqual(["profileName", "profileLogin", "profileEmail"].map { app.textFields[$0].label },
                           ["Your name", "Name you sign in with", "Email (optional)"], "What VoiceOver says of them")
            picture("question-\(look)")
            XCTAssertTrue(reaches(app.buttons["saveProfile"], in: app), "Save can't be reached")
            picture("question-\(look)-end")
            app.buttons["saveProfile"].tap()
            XCTAssertTrue(app.staticTexts["Fill in your name"].waitForExistence(timeout: 20), "The NAS says what's missing")
            XCTAssertTrue(reaches(app.buttons["continueForNow"], in: app))
            picture("question-\(look)-refused")
            app.buttons["continueForNow"].tap()
            XCTAssertTrue(isHome(app))
            signOut(app)
        }
    }

    /// Asked once, answered, and not asked again after the app was closed. From then on that name signs in as well.
    func testTheQuestionIsAskedOnce() async throws {
        try mayChange()
        try await needs(named: false)
        let app = try connected()
        try signIn(app)
        XCTAssertTrue(app.buttons["saveProfile"].waitForExistence(timeout: 20))
        typeIn("Sam Okafor", "profileName", of: app)
        XCTAssertEqual(app.textFields["profileLogin"].value as? String, "sam")
        for next in ["profileLogin", "profileEmail"] {
            app.typeText("\n")
            // The return key leads on to the next field. What's typed on the way there would be lost
            XCTAssertTrue(comes { app.textFields.matching(NSPredicate(format: "hasKeyboardFocus == true")).matching(identifier: next).firstMatch.exists })
        }
        app.typeText("sam@example.com")
        XCTAssertEqual(app.textFields["profileEmail"].value as? String, "sam@example.com")
        picture("question-filled-in")
        XCTAssertTrue(reaches(app.buttons["saveProfile"], in: app))
        app.buttons["saveProfile"].tap()
        // With the keyboard up XCTest can still have the button where it was before the page moved up to the field, and then the tap goes
        // under it. That tap has it look again
        if !app.buttons["saveProfile"].waitForNonExistence(timeout: 3) { app.buttons["saveProfile"].tap() }
        // With a sign-in name there now, iOS can ask to keep it with the password
        turnDownSaving(app)
        XCTAssertTrue(isHome(app))
        picture("question-answered")

        app.terminate()
        app.launchArguments = []
        app.launch()
        XCTAssertTrue(isHome(app))
        XCTAssertFalse(app.buttons["saveProfile"].exists)
        picture("question-not-asked-again")

        signOut(app)
        XCTAssertTrue(app.textFields["name"].waitForExistence(timeout: 20))
        typeIn("Sam", "name", of: app)
        typeIn(password, "password", of: app)
        app.buttons["signin"].tap()
        XCTAssertTrue(isHome(app))
        turnDownSaving(app)
        XCTAssertFalse(app.buttons["saveProfile"].exists)
        signOut(app)
    }

    // ---------------------------------------------------------------- one's own account

    /// The owner's, from the name on top of Settings down to its end, and by way of the address for a forgotten password to the account that sends the
    /// codes. Nothing is sent.
    func testYourAccountAsTheOwner() async throws {
        try await needs(named: true)
        for look in Look.allCases {
            let app = try connected(look)
            try signIn(app)
            openAccount(app, "owner-\(look)")
            XCTAssertTrue(reaches(line(Self.passkeys, of: app), in: app), "\(look)")
            for row in ["editDetails", "myPassword", "myTwoStep", "mySignIns", "myReset", "otherPeople"] {
                XCTAssertTrue(reaches(one(row, of: app), in: app), "\(row), \(look)")
            }
            visitSending(app, "reset-\(look)")
            signOut(app, on: "account-owner-\(look)-end")
        }
    }

    /// An Admin has all of it but the password reset.
    func testYourAccountAsAnAdmin() async throws {
        try await needs(named: true, account: "alex")
        for look in Look.allCases {
            let app = try connected(look)
            try signIn(app, as: "alex")
            openAccount(app, "admin-\(look)")
            XCTAssertTrue(reaches(line("You run this Nasby along with its owner.", of: app), in: app), "\(look)")
            XCTAssertTrue(reaches(line(Self.passkeys, of: app), in: app), "\(look)")
            for row in ["editDetails", "myPassword", "myTwoStep", "mySignIns", "otherPeople"] { XCTAssertTrue(reaches(one(row, of: app), in: app), "\(row), \(look)") }
            XCTAssertFalse(one("myReset", of: app).exists)
            signOut(app, on: "account-admin-\(look)-end")
        }
    }

    /// Everybody else reads what they can do here and what not.
    func testYourAccountAsAContributor() async throws {
        try await needs(named: true, account: "mira")
        for look in Look.allCases {
            let app = try connected(look)
            try signIn(app, as: "mira")
            openAccount(app, "contributor-\(look)")
            XCTAssertTrue(reaches(one("editDetails", of: app), in: app))
            for words in ["You can open and search Photos and House. There you can also add files and use Ask.",
                          "You can't organize and edit, delete, share or open add-on pages there. Ask whoever runs Nasby if you need it.",
                          "Users/mira is your private folder. You can do everything there, and only you and whoever runs Nasby can open it."] {
                XCTAssertTrue(reaches(line(words, of: app), in: app), "\(words), \(look)")
            }
            XCTAssertTrue(reaches(line(Self.passkeys, of: app), in: app), "\(look)")
            for row in ["myPassword", "mySignIns"] { XCTAssertTrue(reaches(one(row, of: app), in: app), "\(row), \(look)") }
            for row in ["myTwoStep", "myReset", "otherPeople"] { XCTAssertFalse(one(row, of: app).exists, row) }
            signOut(app, on: "account-contributor-\(look)-end")
        }
    }

    /// The pages that its rows lead to, down to the end of each. Nothing is sent.
    func testThePagesBehindIt() async throws {
        try await needs(named: true, account: "alex")
        for look in [Look.dark, .largest, .sideways] {
            let app = try connected(look)
            try signIn(app, as: "alex")
            openAccount(app)
            for (row, title, last) in [("editDetails", "Your details", "You sign in as alex. The owner can change that."),
                                       ("myPassword", "Change your password", "Changing it signs you out everywhere else."),
                                       ("myTwoStep", "Two-step sign-in", "Turn on two-step sign-in"), ("mySignIns", "Where you're signed in", "this one")] {
                XCTAssertTrue(reaches(one(row, of: app), in: app), "\(row), \(look)")
                one(row, of: app).tap()
                XCTAssertTrue(app.navigationBars[title].waitForExistence(timeout: 20), title)
                XCTAssertTrue(reaches(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", last)).firstMatch, in: app), "\(last), \(look)")
                picture("page-\(row)-\(look)")
                if row == "myTwoStep" {
                    app.buttons["Turn on two-step sign-in"].tap()
                    XCTAssertTrue(app.secureTextFields["Your NAS password"].waitForExistence(timeout: 20))
                    XCTAssertTrue(reaches(app.buttons["Continue"], in: app), "\(look)")
                    picture("page-myTwoStep-\(look)-sheet")
                    app.navigationBars.buttons["Cancel"].tap()
                }
                goBack(app, from: title)
            }
            signOut(app)

            // The owner has the name to sign in with and the email there as well
            try signIn(app)
            openAccount(app)
            XCTAssertTrue(reaches(one("editDetails", of: app), in: app), "\(look)")
            one("editDetails", of: app).tap()
            XCTAssertTrue(app.navigationBars["Your details"].waitForExistence(timeout: 20))
            XCTAssertTrue(reaches(app.textFields["profileName"], in: app), "\(look)")
            picture("page-editDetails-owner-\(look)")
            XCTAssertTrue(reaches(app.textFields["profileEmail"], in: app), "\(look)")
            XCTAssertFalse(line("For resetting your password, once Nasby can send email. It stays on this NAS.", of: app).exists, "Codes go to another address")
            picture("page-editDetails-owner-\(look)-end")
            goBack(app, from: "Your details")
            signOut(app)
        }
    }

    /// Once there's an email account to send with, the way to it is at the end of the page for the address. This one is made up, and nothing is sent.
    func testTheAccountThatSendsIsFound() async throws {
        try mayChange()
        try await needs(named: true)
        let browser = Browser("The walk", at: try nas()), mail = "nasby@example.com"
        try await browser.ask("api/login", ["password": password])
        try await browser.ask("api/settings", ["smtp_host": "127.0.0.1", "smtp_user": mail, "smtp_password": "made up", "smtp_from": mail], by: "PUT")
        for look in [Look.dark, .largest, .sideways] {
            let app = try connected(look)
            try signIn(app)
            openAccount(app)
            visitSending(app, "reset-can-send-\(look)")
            signOut(app)
        }
        try await browser.ask("api/settings", ["smtp_host": "", "smtp_user": "", "smtp_password": "__clear__", "smtp_from": ""], by: "PUT")
        try await browser.ask("api/logout", [:])
    }

    /// Mira is called something else, and herself again. What the NAS won't have stays as it was typed.
    func testANameIsChanged() async throws {
        try mayChange()
        try await needs(named: true, account: "mira")
        let app = try connected()
        try signIn(app, as: "mira")
        openAccount(app)
        one("editDetails", of: app).tap()
        let field = app.textFields["profileName"]
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        XCTAssertEqual(field.value as? String, "Mira")
        XCTAssertFalse(app.textFields["profileLogin"].exists, "Only whoever runs Nasby can change that")
        XCTAssertFalse(app.buttons["saveDetails"].isEnabled)

        let long = Array(repeating: "Mira", count: 13).joined(separator: " ")
        retype(long, "profileName", of: app)
        app.buttons["saveDetails"].tap()
        XCTAssertTrue(says("Use a name of up to 60 characters", app))
        picture("details-refused")
        app.alerts.buttons.firstMatch.tap()
        XCTAssertEqual(field.value as? String, long)

        retype("Mira Okafor", "profileName", of: app)
        picture("details-typed")
        app.buttons["saveDetails"].tap()
        XCTAssertTrue(says("Saved", app))
        XCTAssertTrue(says("Mira Okafor", app))
        picture("details-saved")
        goBack(app, from: "Your account")
        XCTAssertTrue(one("yourAccount", of: app).waitForExistence(timeout: 10))
        XCTAssertEqual(one("yourAccount", of: app).label, "Signed in as Mira Okafor, Contributor")
        picture("details-saved-settings")

        one("yourAccount", of: app).tap()
        one("editDetails", of: app).tap()
        retype("Mira\n", "profileName", of: app)
        XCTAssertTrue(says("Saved", app))
        signOut(app)
    }

    /// Two browsers are signed in as well. One is signed out by its row, and the other with everybody else who's in there as Mira.
    func testWhereOneIsSignedIn() async throws {
        try mayChange()
        try await needs(named: true, account: "mira")
        let safari = Browser("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Safari/605.1.15", at: try nas())
        let firefox = Browser("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0", at: try nas())
        for browser in [safari, firefox] { try await browser.ask("api/login", ["name": "mira", "password": peoples]) }
        let app = try connected()
        try signIn(app, as: "mira")
        openAccount(app)
        one("mySignIns", of: app).tap()
        let out = app.buttons.matching(NSPredicate(format: "label == 'Sign out Firefox on Windows'"))
        XCTAssertTrue(out.firstMatch.waitForExistence(timeout: 20))
        XCTAssertTrue(app.buttons["Sign out Safari on Mac"].exists)
        XCTAssertTrue(says("this one", app))
        XCTAssertTrue(says(device == "iPad" ? "Nasby on an iPad" : "Nasby on an iPhone", app))
        picture("signed-in")
        let before = out.count
        out.firstMatch.tap()
        XCTAssertTrue(says("Signed out 1", app))
        picture("signed-in-one-less")
        XCTAssertTrue(comes { out.count == before - 1 })

        app.buttons["endOthers"].tap()
        XCTAssertTrue(says("They'll need the password again.", app))
        picture("signed-in-asks")
        answer(app.sheets.buttons["Sign out everywhere else"].firstMatch)
        XCTAssertTrue(app.buttons["endOthers"].waitForNonExistence(timeout: 20))
        picture("signed-in-alone")
        for browser in [safari, firefox] {
            let isIn = (try? await browser.ask("api/me")) != nil
            XCTAssertFalse(isIn)
        }
        goBack(app, from: "Where you're signed in")
        let row = one("mySignIns", of: app)
        XCTAssertTrue(comes { "\(row.label) \(row.value ?? "")".filter(\.isNumber) == "1" }, "The page before it has heard of that")
        signOut(app)
    }

    /// A new password, for the owner and for somebody else, and then the old one again. Neither signs this iPhone out, also once the app was closed.
    func testAPasswordIsChanged() async throws {
        try mayChange()
        for (name, old, said) in [(nil as String?, password, "Password changed. Every other browser is signed out."),
                                  ("mira", peoples, "Password changed. Your other browsers are signed out.")] {
            try await needs(named: true, account: name)
            let new = "Copper-Kettle-73-Meadow"
            let app = try connected()
            try signIn(app, as: name)
            openAccount(app)
            one("myPassword", of: app).tap()
            typeNewPassword(old, new, again: "Copper-Kettle-74-Meadow", app)
            XCTAssertTrue(says("The two don't match", app))
            XCTAssertFalse(app.buttons["Change password"].isEnabled)
            picture("password-differs-\(name ?? "owner")")
            app.navigationBars.buttons["Cancel"].tap()
            answer(app.sheets.buttons["Discard changes"].firstMatch)

            for (now, next) in [(old, new), (new, old)] {
                XCTAssertTrue(one("myPassword", of: app).waitForExistence(timeout: 20))
                one("myPassword", of: app).tap()
                let wrong = "not this one", fields = ["Current password", "New password", "Type it again"].map { app.secureTextFields[$0] }
                typeNewPassword(wrong, next, again: next, app)
                XCTAssertTrue(reaches(app.buttons["Change password"], in: app))
                app.buttons["Change password"].tap()
                XCTAssertTrue(says("Your current password isn't right", app))
                picture("password-refused-\(name ?? "owner")")
                app.alerts.buttons.firstMatch.tap()
                XCTAssertEqual(fields.map { ($0.value as? String)?.count }, [wrong.count, next.count, next.count], "What was typed stays")
                XCTAssertTrue(reaches(fields[0], in: app))
                fields[0].tap()
                fields[0].typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: wrong.count) + now)
                XCTAssertTrue(reaches(app.buttons["Change password"], in: app))
                app.buttons["Change password"].tap()
                XCTAssertTrue(says(said, app))
                picture("password-changed-\(name ?? "owner")")
                turnDownSaving(app)
                goBack(app, from: "Change your password")
            }
            app.terminate()
            app.launchArguments = []
            app.launch()
            XCTAssertTrue(isHome(app))
            signOut(app)
        }
    }

    /// Two-step sign-in, from the key to the recovery codes, others in their place, and off again. How many of those are left the owner reads as well.
    func testTwoStepSignInGoesOnAndOff() async throws {
        try mayChange()
        try await needs(named: true, account: "alex")
        for name in ["alex", nil] {
            let app = try connected(), who = name ?? "owner", own = name == nil ? password : peoples
            /// So many recovery codes, as the owner reads it. An Admin's page says nothing about that.
            func isLeft(_ n: Int) -> Bool {
                if name == nil { return says("\(n) recovery codes left", app) }
                return !app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'codes left'")).firstMatch.exists
            }
            try signIn(app, as: name)
            openAccount(app)
            one("myTwoStep", of: app).tap()
            app.buttons["Turn on two-step sign-in"].tap()
            let field = app.secureTextFields["Your NAS password"]
            XCTAssertTrue(field.waitForExistence(timeout: 20))
            field.tap()
            field.typeText("not this one\n")
            XCTAssertTrue(says("Your password isn't right", app))
            picture("two-step-\(who)-wrong-password")
            app.alerts.buttons.firstMatch.tap()
            XCTAssertEqual((field.value as? String)?.count, "not this one".count, "What was typed stays")
            field.tap()
            field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 20) + own + "\n")
            turnDownSaving(app)
            let key = app.staticTexts.matching(NSPredicate(format: "label MATCHES '([A-Z2-7]{4} ?){4,}'")).firstMatch
            XCTAssertTrue(reaches(key, in: app))
            picture("two-step-\(who)-key")
            let six = app.textFields["The 6-digit code"]
            XCTAssertTrue(reaches(six, in: app))
            six.tap()
            six.typeText(Self.code(for: key.label))
            XCTAssertTrue(reaches(app.buttons["Turn on"], in: app))
            app.buttons["Turn on"].tap()
            XCTAssertTrue(app.buttons["I've saved them"].waitForExistence(timeout: 20))
            picture("two-step-\(who)-codes")
            let recovery = app.staticTexts.matching(NSPredicate(format: "label MATCHES '[0-9a-f]{4}(-[0-9a-f]{4}){2}'")).firstMatch.label
            app.buttons["I've saved them"].tap()
            XCTAssertTrue(app.buttons["Turn off"].waitForExistence(timeout: 20))
            XCTAssertTrue(isLeft(10))
            picture("two-step-\(who)-on")

            // One of them signs in a browser. The page hears of that when it's pulled down
            let browser = Browser("The walk", at: try nas())
            try await browser.ask("api/login", ["name": name ?? "", "password": own, "code": recovery])
            try await browser.ask("api/logout", [:])
            let (from, to) = (CGVector(dx: 0.5, dy: 0.3), CGVector(dx: 0.5, dy: 0.9)), page = app.collectionViews.firstMatch
            page.coordinate(withNormalizedOffset: from).press(forDuration: 0.05, thenDragTo: page.coordinate(withNormalizedOffset: to))
            XCTAssertTrue(isLeft(9))
            goBack(app, from: "Two-step sign-in")
            let row = one("myTwoStep", of: app)
            XCTAssertTrue(comes { "\(row.label) \(row.value ?? "")".contains("On") })
            XCTAssertTrue(isLeft(9))
            picture("two-step-\(who)-row")
            row.tap()

            XCTAssertTrue(app.buttons["New recovery codes"].waitForExistence(timeout: 20))
            app.buttons["New recovery codes"].tap()
            XCTAssertTrue(field.waitForExistence(timeout: 20))
            field.tap()
            field.typeText(own + "\n")
            turnDownSaving(app)
            XCTAssertTrue(app.buttons["I've saved them"].waitForExistence(timeout: 20))
            picture("two-step-\(who)-new-codes")
            app.buttons["I've saved them"].tap()
            XCTAssertTrue(app.buttons["Turn off"].waitForExistence(timeout: 20))
            XCTAssertTrue(isLeft(10))
            app.buttons["Turn off"].tap()
            XCTAssertTrue(field.waitForExistence(timeout: 20))
            field.tap()
            field.typeText(own)
            picture("two-step-\(who)-turn-off")
            field.typeText("\n")
            XCTAssertTrue(says("Two-step sign-in is off", app))
            XCTAssertTrue(app.buttons["Turn on two-step sign-in"].waitForExistence(timeout: 20))
            turnDownSaving(app)
            picture("two-step-\(who)-off")
            goBack(app, from: "Two-step sign-in")
            signOut(app)
        }
    }

    /// On a NAS from before accounts had switches the name on top of Settings leads nowhere. An owner has their password on Security, and somebody
    /// else on the page that says who they are there. From down there it's shorter to "Sign out" by way of Home.
    func testAnOlderNASHasThePagesItHad() async throws {
        try await needs(named: nil)
        let app = try connected()
        try signIn(app)
        XCTAssertTrue(isHome(app))
        openSettings(app)
        XCTAssertTrue(app.buttons["nasAddress"].waitForExistence(timeout: 10))
        XCTAssertFalse(one("yourAccount", of: app).exists)
        picture("older-owner-settings")
        for title in ["NAS settings", "Security"] {
            let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", title)).firstMatch
            XCTAssertTrue(reaches(row, in: app), title)
            row.tap()
            XCTAssertTrue(app.navigationBars[title].waitForExistence(timeout: 20), title)
        }
        XCTAssertTrue(app.buttons["Turn on two-step sign-in"].waitForExistence(timeout: 20))
        picture("older-owner-security")
        for title in ["Security", "NAS settings", "Settings"] { goBack(app, from: title) }
        signOut(app)
    }

    /// There Mira has to be given an account by hand first: PEOPLE=1 is for a NAS with switches.
    func testAnOlderNASHasTheAccountItHad() async throws {
        try await needs(named: nil, account: "mira")
        let app = try connected()
        try signIn(app, as: "mira")
        XCTAssertTrue(isHome(app))
        openSettings(app)
        XCTAssertTrue(app.buttons["nasAddress"].waitForExistence(timeout: 10))
        XCTAssertFalse(one("yourAccount", of: app).exists)
        picture("older-account-settings")
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Your account'")).firstMatch
        XCTAssertTrue(reaches(row, in: app))
        picture("older-account-row")
        row.tap()
        XCTAssertTrue(app.secureTextFields["Current password"].waitForExistence(timeout: 20))
        XCTAssertFalse(one("editDetails", of: app).exists)
        XCTAssertFalse(one("mySignIns", of: app).exists)
        picture("older-account")
        for title in ["Your account", "Settings"] { goBack(app, from: title) }
        signOut(app)
    }

    // ---------------------------------------------------------------- other people's accounts

    /// Every way it can look, in tests of their own: one that fails doesn't hide the others.
    func testOtherPeopleAsTheOwner() async throws { for look in [Look.dark, .light] { try await lookAtOtherPeople(look) } }
    func testOtherPeopleInTheLargestText() async throws { try await lookAtOtherPeople(.largest) }
    func testOtherPeopleWithTheIPhoneOnItsSide() async throws { try await lookAtOtherPeople(.sideways) }

    /// The list, the page for somebody new, Mira's and those behind it, each down to its end, as the owner. Nothing is sent.
    private func lookAtOtherPeople(_ look: Look) async throws {
        try await needs(named: true, account: "mira")
        let app = try connected(look)
        try signIn(app)
        openPeople(app, "owner-\(look)")
        for name in ["Alex", "Kim", "Mira", "Tax helper"] { XCTAssertTrue(reaches(person(name, app), in: app), "\(name), \(look)") }
        XCTAssertTrue(reaches(one("addSomeone", of: app), in: app), "\(look)")
        XCTAssertTrue(reaches(one("privateFolders", of: app), in: app), "\(look)")
        picture("people-owner-\(look)-end")
        press("addSomeone", app, isAbove: true)
        // In large text on a small screen the list can still be moving, and the tap only stops it
        if !app.navigationBars["Add someone"].waitForExistence(timeout: 5) { press("addSomeone", app, isAbove: true) }
        XCTAssertTrue(app.navigationBars["Add someone"].waitForExistence(timeout: 20))
        picture("add-\(look)")
        XCTAssertTrue(reaches(one("saveAccount", of: app), in: app), "\(look)")
        picture("add-\(look)-end")
        goBack(app, from: "Add someone")
        lookAtPrivateFolders(app, "owner-\(look)")

        open("Mira", app)
        // On its side the bar makes way while a page is read on, as long as there's nothing to save
        XCTAssertTrue(app.buttons["saveAbove"].waitForExistence(timeout: 20), "\(look)")
        XCTAssertFalse(app.buttons["saveAbove"].isEnabled, "Nothing has changed")
        picture("person-\(look)")
        // On its side the page is two lists beside each other, and what brought the end of the one into sight took the other past its first rows
        func isPassed(_ row: String) -> Bool { look == .sideways && row == "lastDay" }
        for row in ["onlySome", "role", "right-addons", "lastDay", "saveAccount", "setPassword", "accountOptions"] {
            XCTAssertTrue(reaches(one(row, of: app), in: app, isAbove: isPassed(row)), "\(row), \(look)")
            if row != "onlySome" { picture("person-\(look)-\(row)") }
        }
        XCTAssertTrue(reaches(app.buttons["Delete account"], in: app), "\(look)")
        picture("person-\(look)-end")
        goBack(app, from: "Mira")
        open("Mira", app)
        for (row, title, last) in [("editNames", "Mira's names", "Their private folder gets this name too."), ("onlySome", "Only some folders", "Choose another folder"),
                                   ("role", "Role", "Runs Nasby with you"), ("lastDay", "Last day", "For a guest, a tenant or an accountant."),
                                   ("setPassword", "Set a new password", "Set password"), ("accountOptions", "Menu & options", "You're changing Mira's menu and options.")] {
            press(row, app, isAbove: isPassed(row))
            XCTAssertTrue(app.navigationBars[title].waitForExistence(timeout: 20), title)
            XCTAssertTrue(reaches(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", last)).firstMatch, in: app), "\(last), \(look)")
            picture("person-\(look)-behind-\(row)")
            goBack(app, from: title)
        }
        XCTAssertTrue(reaches(one("saveAccount", of: app), in: app, isAbove: true), "\(look)")
        XCTAssertFalse(one("saveAccount", of: app).isEnabled, "Looking changes nothing")
        for title in ["Mira", "Other people", "Your account"] { goBack(app, from: title) }
        signOut(app)
    }

    /// Somebody from their first day here to their last, and what a browser of theirs hears of it. What's sent by itself leaves alone what isn't saved,
    /// and that isn't lost without a word.
    func testSomebodyIsAddedChangedAndDeleted() async throws {
        try mayChange()
        try await needs(named: true, account: "mira")
        let nas = try nas(), new = "Copper-Kettle-73-Meadow"
        let theirs = Browser("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Safari/605.1.15", at: nas)
        func comesIn(_ word: String) async -> Bool { (try? await theirs.ask("api/login", ["name": "noor", "password": word])) != nil }
        func isIn() async -> Bool { (try? await theirs.ask("api/me")) != nil }
        let owner = Browser("The walk", at: nas)
        try await owner.ask("api/login", ["password": password])
        addTeardownBlock {
            try await owner.delete("noor")
            try await owner.ask("api/logout", [:])
        }

        let app = try connected()
        try signIn(app)
        openPeople(app)
        press("addSomeone", app)
        XCTAssertTrue(app.navigationBars["Add someone"].waitForExistence(timeout: 20))
        picture("add")
        press("saveAccount", app)
        XCTAssertTrue(says("Fill in their name", app))
        picture("add-refused")
        XCTAssertTrue(reaches(one("theirName", of: app), in: app, isAbove: true))
        typeIn("Noor Haddad", "theirName", of: app)
        XCTAssertEqual(one("theirLogin", of: app).value as? String, "noor")
        app.typeText("\n")
        press("theirPassword", app)
        typeTheirPassword(peoples, app)
        picture("add-password")
        press("savePassword", app)
        XCTAssertTrue(app.navigationBars["Add someone"].waitForExistence(timeout: 20))
        XCTAssertTrue(says("Set", at: "theirPassword", app))
        // iOS would bring it back with the page, over rows that couldn't be scrolled out from under it then
        XCTAssertFalse(app.keyboards.firstMatch.waitForExistence(timeout: 2))
        picture("add-named")

        press("onlySome", app)
        press("chooseFolder", app)
        XCTAssertTrue(app.navigationBars["Which folder may they open?"].waitForExistence(timeout: 20))
        let documents = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Documents, folder'")).firstMatch
        XCTAssertTrue(reaches(documents, in: app))
        XCTAssertFalse(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Users, folder'")).firstMatch.exists, "Everybody's private folders are in there")
        picture("add-which-folder")
        documents.tap()
        XCTAssertTrue(app.navigationBars["Documents"].waitForExistence(timeout: 20))
        app.navigationBars.buttons["Choose"].tap()
        XCTAssertTrue(app.buttons["Remove Documents"].waitForExistence(timeout: 20))
        picture("add-some-folders")
        goBack(app, from: "Only some folders")

        press("role", app)
        XCTAssertTrue(one("role-admin", of: app).waitForExistence(timeout: 20), "The owner can make one")
        picture("add-role")
        press("role-contributor", app)
        flip("right-delete", app)
        XCTAssertTrue(reaches(app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH 'Changed from what Contributor starts with.'")).firstMatch, in: app))
        picture("add-what-they-can-do")
        press("lastDay", app)
        let day = pickADayNextMonth(app)
        picture("add-last-day")
        goBack(app, from: "Last day")
        XCTAssertTrue(reaches(one("lastDay", of: app), in: app))
        XCTAssertTrue(says(day, at: "lastDay", app))
        XCTAssertTrue(reaches(one("saveAccount", of: app), in: app))
        picture("add-filled-in")
        one("saveAccount", of: app).tap()
        XCTAssertTrue(says("Account made. Noor Haddad signs in as noor.", app))
        XCTAssertTrue(reaches(person("Noor Haddad", app), in: app))
        picture("add-made")
        var isSo = await comesIn(peoples)
        XCTAssertTrue(isSo, "They can sign in")

        // What isn't saved is asked about, and thrown away only for a yes. The open tab, tapped once more, leads back to it and not past it
        open("Noor Haddad", app)
        press("lastDay", app)
        press("noEnd", app)
        app.buttons["tab-home"].tap()
        XCTAssertTrue(app.navigationBars["Noor Haddad"].waitForExistence(timeout: 20))
        flip("right-organize", app, isAbove: true)
        picture("person-changed")
        // Without any folder it isn't sent, and why comes into sight, however far down it stands
        press("onlySome", app, isAbove: true)
        XCTAssertTrue(app.buttons["Remove Documents"].waitForExistence(timeout: 20))
        app.buttons["Remove Documents"].tap()
        goBack(app, from: "Only some folders")
        app.buttons["saveAbove"].tap()
        XCTAssertTrue(says("Choose at least one folder, or Everything", app))
        let why = one("trouble", of: app)
        XCTAssertTrue(comes { why.exists && app.frame.contains(why.frame) && why.isHittable })
        picture("person-refused")
        app.navigationBars.buttons["Cancel"].tap()
        XCTAssertTrue(app.sheets.buttons["Discard changes"].firstMatch.waitForExistence(timeout: 20))
        picture("person-leaving")
        answer(app.sheets.buttons["Discard changes"].firstMatch)
        open("Noor Haddad", app)
        XCTAssertTrue(reaches(one("right-organize", of: app), in: app))
        XCTAssertEqual(app.switches["right-organize"].value as? String, "0")
        XCTAssertTrue(reaches(one("lastDay", of: app), in: app))
        XCTAssertTrue(says(day, at: "lastDay", app))

        // Sensitive photos by themselves, and then the rest
        flip("right-organize", app, isAbove: true)
        // A menu: it opens at what's chosen, at the row's end, and not by the middle
        XCTAssertTrue(reaches(one("sensitive", of: app), in: app))
        one("sensitive", of: app).tap()
        app.buttons["Always hidden"].firstMatch.tap()
        XCTAssertTrue(says("Saved", app))
        XCTAssertTrue(comes { app.buttons["saveAbove"].exists && app.buttons["saveAbove"].isEnabled }, "The switch isn't saved yet")
        picture("person-sensitive")
        isSo = await isIn()
        XCTAssertTrue(isSo, "Nothing has changed about what they can do")
        app.buttons["saveAbove"].tap()
        XCTAssertTrue(comes { app.buttons["saveAbove"].exists && !app.buttons["saveAbove"].isEnabled })
        picture("person-saved")
        isSo = await isIn()
        XCTAssertFalse(isSo, "They sign in again")
        isSo = await comesIn(peoples)
        XCTAssertTrue(isSo)

        ask("Turn off for now", "They're signed out, and links they made stop working until you turn it on again. Nothing is deleted.", app)
        XCTAssertTrue(says("Turned off", app))
        picture("person-turned-off")
        isSo = await isIn()
        XCTAssertFalse(isSo)
        isSo = await comesIn(peoples)
        XCTAssertFalse(isSo)
        goBack(app, from: "Noor Haddad")
        XCTAssertTrue(reaches(person("Noor Haddad", app), in: app))
        XCTAssertTrue(person("Noor Haddad", app).label.contains("Off"))
        picture("people-turned-off")
        open("Noor Haddad", app)
        let on = app.buttons["Turn on again"]
        XCTAssertTrue(reaches(on, in: app))
        on.tap()
        XCTAssertTrue(says("Turned on", app))

        press("setPassword", app)
        typeTheirPassword(new, app)
        picture("person-new-password")
        press("savePassword", app)
        XCTAssertTrue(says("Password set", app))
        isSo = await comesIn(peoples)
        XCTAssertFalse(isSo)
        isSo = await comesIn(new)
        XCTAssertTrue(isSo)
        XCTAssertTrue(app.navigationBars["Noor Haddad"].waitForExistence(timeout: 20))

        XCTAssertTrue(reaches(one("editNames", of: app), in: app, isAbove: true))
        one("editNames", of: app).tap()
        retype("Noor H", "theirName", of: app)
        picture("person-names")
        app.buttons["saveNames"].tap()
        XCTAssertTrue(app.navigationBars["Noor H"].waitForExistence(timeout: 20))
        picture("person-renamed")
        XCTAssertTrue(reaches(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'Safari on Mac'")).firstMatch, in: app))
        ask("Sign out everywhere", "They can sign in again.", app)
        XCTAssertTrue(says("Signed out", app))
        XCTAssertTrue(says("Not signed in anywhere.", app))
        isSo = await isIn()
        XCTAssertFalse(isSo)
        ask("Delete account", "They're signed out everywhere, and the links they made stop working. Their files stay on the NAS.", app)
        XCTAssertTrue(says("Account deleted", app))
        XCTAssertTrue(app.navigationBars["Other people"].waitForExistence(timeout: 20))
        XCTAssertFalse(person("Noor", app).exists)
        picture("people-one-less")
        for title in ["Other people", "Your account"] { goBack(app, from: title) }
        signOut(app)
    }

    /// An Admin has the same list. The page of another one, and of the account they're signed in with, is only to read, and they can't make one.
    func testOtherPeopleAsAnAdmin() async throws {
        try mayChange()
        try await needs(named: true, account: "alex")
        let owner = Browser("The walk", at: try nas())
        try await owner.ask("api/login", ["password": password])
        addTeardownBlock {
            try await owner.delete("noor")
            try await owner.ask("api/logout", [:])
        }
        try await owner.send("POST", "api/accounts", Data(#"{"name": "noor", "display": "Noor", "password": "\#(peoples)", "level": "admin", "everything": true}"#.utf8))
        for look in [Look.dark, .light, .largest] {
            let app = try connected(look)
            try signIn(app, as: "alex")
            openPeople(app, "admin-\(look)")
            for name in ["Alex", "Noor"] {
                open(name, app)
                XCTAssertTrue(says("\(name) is an Admin. Only the owner can change an Admin's account.", app))
                for row in ["editNames", "role", "saveAbove", "saveAccount", "setPassword", "accountOptions"] { XCTAssertFalse(one(row, of: app).exists, row) }
                picture("person-admin-\(look)-\(name)")
                goBack(app, from: name)
            }
            open("Kim", app)
            press("role", app)
            XCTAssertTrue(app.navigationBars["Role"].waitForExistence(timeout: 20))
            picture("person-admin-\(look)-role")
            XCTAssertTrue(reaches(one("role-editor", of: app), in: app))
            app.collectionViews.firstMatch.swipeUp()
            XCTAssertFalse(one("role-admin", of: app).exists, "Editor is the last")
            for title in ["Role", "Kim"] { goBack(app, from: title) }
            lookAtPrivateFolders(app, "admin-\(look)")
            for title in ["Other people", "Your account"] { goBack(app, from: title) }
            signOut(app)
        }
    }

    /// On a NAS from before accounts had switches the list and the form are what they were. Nothing is sent.
    func testAnOlderNASHasTheListItHad() async throws {
        try await needs(named: nil)
        let app = try connected()
        try signIn(app)
        XCTAssertTrue(isHome(app))
        openSettings(app)
        for title in ["NAS settings", "People & sharing", "Accounts"] {
            let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", title)).firstMatch
            XCTAssertTrue(reaches(row, in: app), title)
            row.tap()
            XCTAssertTrue(app.navigationBars[title].waitForExistence(timeout: 20), title)
        }
        XCTAssertTrue(app.buttons["Add an account"].waitForExistence(timeout: 20))
        for name in ["addSomeone", "privateFolders"] { XCTAssertFalse(one(name, of: app).exists, name) }
        picture("older-accounts")
        // Not every NAS of ours that's that old has anybody besides its owner
        if person("mira", app).exists {
            person("mira", app).tap()
            XCTAssertTrue(app.navigationBars["mira"].waitForExistence(timeout: 20))
            picture("older-accounts-mira")
            XCTAssertTrue(reaches(app.buttons["Delete account"], in: app))
            for name in ["role", "saveAbove", "saveAccount", "setPassword"] { XCTAssertFalse(one(name, of: app).exists, name) }
            picture("older-accounts-mira-end")
            goBack(app, from: "mira")
        }
        app.buttons["Add an account"].tap()
        XCTAssertTrue(app.navigationBars["New account"].waitForExistence(timeout: 20))
        picture("older-accounts-new")
        app.navigationBars.buttons["Cancel"].tap()
        for title in ["Accounts", "People & sharing", "NAS settings", "Settings"] { goBack(app, from: title) }
        signOut(app)
    }

    // ---------------------------------------------------------------- any that has a password

    /// The sign-in card as it is at this one.
    func testTheSignInCard() throws {
        for look in [Look.dark, .light] {
            let app = try connected(look)
            guard app.buttons["signin"].waitForExistence(timeout: 20) else { throw XCTSkip("Nobody has set this one up yet") }
            picture("sign-in-\(look)")
        }
    }

    // ---------------------------------------------------------------- NAS settings

    /// Its list in the web's order, and what's behind the pages that are new there. The owner's Activity has the browsers that are signed in on it, and leads
    /// on to the log.
    func testNASSettingsAsTheOwner() async throws {
        try await needs(named: true)
        for look in Look.allCases {
            let app = try connected(look)
            try signIn(app)
            walkNASSettings(app, "owner-\(look)") {
                XCTAssertTrue(says("Signed-in browsers", app), "\(look)")
                XCTAssertTrue(says("this one", app), "\(look)")
                let log = one("whatHappened", of: app)
                XCTAssertTrue(reaches(log, in: app), "\(look)")
                picture("activity-owner-\(look)-end")
                log.tap()
                XCTAssertTrue(isLog(app), "\(look)")
                picture("activity-owner-\(look)-log")
                goBack(app, from: "Activity")
                XCTAssertTrue(log.waitForExistence(timeout: 20), "\(look)")
            }
        }
    }

    /// The same list for an Admin, whose Activity is the log itself.
    func testNASSettingsAsAnAdmin() async throws {
        try await needs(named: true, account: "alex")
        for look in Look.allCases {
            let app = try connected(look)
            try signIn(app, as: "alex")
            walkNASSettings(app, "admin-\(look)") { XCTAssertTrue(isLog(app), "\(look)") }
        }
    }

    /// Alex and Kim have a browser there each, and the owner has one besides this iPhone. One is signed out by its row, which says whose it is, and the others
    /// with everybody else.
    func testEverybodysBrowsersAreSignedOut() async throws {
        try mayChange()
        try await needs(named: true, account: "alex")
        let safari = Browser("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Safari/605.1.15", at: try nas())
        let firefox = Browser("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0", at: try nas())
        let chrome = Browser("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36", at: try nas())
        try await safari.ask("api/login", ["password": password])
        for (browser, name) in [(firefox, "alex"), (chrome, "kim")] { try await browser.ask("api/login", ["name": name, "password": peoples]) }
        let app = try connected()
        try signIn(app)
        openNASSettings(app)
        let row = one("nasSettings-security", of: app)
        XCTAssertTrue(reaches(row, in: app))
        row.tap()
        let out = app.buttons.matching(NSPredicate(format: "label == 'Sign out Firefox on Windows, alex'"))
        XCTAssertTrue(out.firstMatch.waitForExistence(timeout: 20))
        for one in ["Sign out Safari on Mac, You", "Sign out Chrome on Linux, kim"] { XCTAssertTrue(app.buttons[one].firstMatch.exists, one) }
        XCTAssertTrue(says(device == "iPad" ? "Nasby on an iPad" : "Nasby on an iPhone", app))
        picture("activity-everybodys")
        let before = out.count
        out.firstMatch.tap()
        XCTAssertTrue(says("Signed out", app))
        picture("activity-everybodys-one-less")
        XCTAssertTrue(comes { out.count == before - 1 })
        for (browser, stays) in [(firefox, false), (safari, true), (chrome, true)] {
            let isIn = (try? await browser.ask("api/me")) != nil
            XCTAssertEqual(isIn, stays)
        }

        let others = one("endOthers", of: app)
        XCTAssertTrue(reaches(others, in: app))
        others.tap()
        XCTAssertTrue(says("Sign out every other browser and phone?", app))
        picture("activity-everybodys-asks")
        answer(app.sheets.buttons["Sign out everywhere else"].firstMatch)
        XCTAssertTrue(others.waitForNonExistence(timeout: 20))
        picture("activity-everybodys-alone")
        for browser in [safari, chrome] {
            let isIn = (try? await browser.ask("api/me")) != nil
            XCTAssertFalse(isIn)
        }
        for title in ["Activity", "NAS settings", "Settings"] { goBack(app, from: title) }
        signOut(app)
    }

    /// What has moved is found by the name it had, and opens where it is now.
    func testASettingIsFoundWhereItIsNow() async throws {
        try await needs(named: true)
        let app = try connected()
        try signIn(app)
        openNASSettings(app)
        for (typed, label, title) in [("home folders", "Private folders", "Private folders"), ("security", "Signed-in browsers", "Activity"),
                                      ("forgot password", "Password reset by email", "Recovery email address"), ("two-factor", "Two-step sign-in", "Your account")] {
            app.buttons["barSearch"].tap()
            typeIn(typed, "barField", of: app)
            let hit = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", label)).firstMatch
            XCTAssertTrue(hit.waitForExistence(timeout: 20), typed)
            picture("find-\(typed)")
            hit.tap()
            XCTAssertTrue(app.navigationBars[title].waitForExistence(timeout: 20), title)
            picture("find-\(typed)-opened")
            goBack(app, from: title)
            // Its bar hears no tap while the page is still sliding back
            try await Task.sleep(for: .seconds(1))
            app.buttons["barFieldClear"].tap()
        }
        for title in ["NAS settings", "Settings"] { goBack(app, from: title) }
        signOut(app)
    }

    // ---------------------------------------------------------------- a NAS that's updated, and goes back

    // One app, never reset between the three, and one practice NAS whose server is changed by hand between them (dev/test_server.py, on one database
    // and WORK): a fresh start of 0.26.0; then the new server with KEEP=1; then 0.26.0 again with KEEP=1. Run one at a time, in this order, with
    // NASBY_TEST_UPDATE=1. NASBY_TEST_AS=Mira does it all as her. Photos have to be allowed before (simctl privacy grant photos).

    func testBeforeTheUpdate() async throws {
        try update()
        try await needs(named: nil)
        let owner = try await theOwner()
        for (name, role, folders) in [("Mira", "editor", [String]()), ("Tom", "viewer", []), ("Kim", "editor", ["Documents"])] {
            struct New: Encodable { var name, role, password: String, folders: [String] }
            try await owner.send("POST", "api/accounts", JSONEncoder().encode(New(name: name, role: role, password: peoples, folders: folders)))
        }
        let app = XCUIApplication()
        app.launchArguments = ["-reset"]
        app.launch()
        XCTAssertTrue(app.textFields["address"].waitForExistence(timeout: 30))
        retype(try nas().absoluteString, "address", of: app)
        app.buttons["connect"].tap()
        let no = app.alerts.buttons["No, another one"]
        if comes({ no.exists || app.buttons["signin"].exists }), no.exists { answer(no) }
        try signIn(app, as: ProcessInfo.processInfo.environment["NASBY_TEST_AS"])
        // A trial before this one can have left something kept for the same address
        if no.waitForExistence(timeout: 5) { answer(no) }
        XCTAssertTrue(isHome(app))

        // The iPhone's own choice of look. After a name and a password the question whether to keep them can come late
        if ProcessInfo.processInfo.environment["NASBY_TEST_AS"] != nil { turnDownSaving(app) }
        openSettings(app)
        press("Appearance", named: "Appearance", app)
        app.buttons["Light"].firstMatch.tap()
        goBack(app, from: "Appearance")
        // Photo backup, into a folder
        XCTAssertTrue(reaches(one("photoBackup", of: app), in: app))
        one("photoBackup", of: app).tap()
        let backup = app.switches.matching(NSPredicate(format: "label CONTAINS 'Back up photos'")).firstMatch
        XCTAssertTrue(reaches(backup, in: app))
        backup.switches.firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Where photos go"].waitForExistence(timeout: 30))
        picture("before-where-photos-go")
        app.staticTexts["Documents"].firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Documents"].waitForExistence(timeout: 20))
        app.navigationBars["Documents"].buttons["Choose"].tap()
        XCTAssertTrue(reaches(one("backupStatus", of: app), in: app))
        try await Task.sleep(for: .seconds(20))
        picture("before-backup")
        goBack(app, from: "Photo backup")
        goBack(app, from: "Settings")

        // A search that was made, and one that's kept
        app.buttons["tab-search"].tap()
        let field = app.textFields["barField"].exists ? app.textFields["barField"] : app.searchFields.firstMatch
        if !field.waitForExistence(timeout: 10) { app.buttons["barSearch"].tap() }
        XCTAssertTrue(field.waitForExistence(timeout: 20))
        field.tap()
        field.typeText("water\n")
        picture("before-searched")
        press("searchView", app)
        // In a menu a button has no identifier of its own
        app.buttons["Save this search…"].tap()
        answer(app.alerts.buttons["Save"])
        picture("before-search")

        // A file kept on the iPhone
        app.terminate()
        app.launchArguments = []
        app.launch()
        XCTAssertTrue(isHome(app))
        keepAFile(app)
        app.terminate()
        app.launch()
        lookAtWhatIsKept(app, "before")
    }

    func testAfterTheUpdate() async throws {
        try update()
        try await needs(named: false)
        let app = XCUIApplication()
        app.launch()
        // The owner is asked for a name, once
        if app.textFields["profileName"].waitForExistence(timeout: 20) {
            picture("after-asks-name")
            typeIn("Sam", "profileName", of: app)
            if app.textFields["profileLogin"].exists { retype("sam", "profileLogin", of: app) }
            let save = app.buttons["Save"].firstMatch
            XCTAssertTrue(reaches(save, in: app))
            save.tap()
        }
        XCTAssertTrue(isHome(app), "Still signed in")
        lookAtWhatIsKept(app, "after")
    }

    func testAfterGoingBack() async throws {
        try update()
        try await needs(named: nil)
        let app = XCUIApplication()
        app.launch()
        XCTAssertFalse(app.textFields["profileName"].waitForExistence(timeout: 10), "No name is asked for")
        // Where their switches were changed on the newer one, that signed them out. In again, all of it is to be there still
        if let name = ProcessInfo.processInfo.environment["NASBY_TEST_AS"], app.buttons["signin"].exists { try signIn(app, as: name); turnDownSaving(app) }
        XCTAssertTrue(isHome(app), "Still signed in")
        lookAtWhatIsKept(app, "back")
        openSettings(app)
        picture("back-settings-end")
        XCTAssertFalse(one("otherPeople", of: app).exists)
    }

    private func update() throws {
        try mayChange()
        guard ProcessInfo.processInfo.environment["NASBY_TEST_UPDATE"] == "1" else { throw XCTSkip("Its server is changed by hand between the three") }
    }

    private func theOwner() async throws -> Browser {
        let owner = Browser("The walk", at: try nas())
        try await owner.ask("api/login", ["password": password])
        return owner
    }

    private func press(_ name: String, named: String, _ app: XCUIApplication) {
        let row = app.buttons[named].firstMatch
        XCTAssertTrue(reaches(row, in: app), named)
        row.tap()
        XCTAssertTrue(app.navigationBars[name].waitForExistence(timeout: 20), name)
    }

    private func keptFile(_ app: XCUIApplication) {
        app.buttons["tab-files"].tap()
        for name in ["Documents,", "Home,", "Home insurance policy"] {
            // Not the tab that's called Home too
            let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@ AND NOT identifier BEGINSWITH 'tab-'", name)).firstMatch
            XCTAssertTrue(reaches(row, in: app), name)
            row.tap()
        }
    }

    private func keepAFile(_ app: XCUIApplication) {
        keptFile(app)
        let keep = app.switches.matching(NSPredicate(format: "label CONTAINS %@", "Keep on this \(device)")).firstMatch
        XCTAssertTrue(reaches(keep, in: app))
        keep.switches.firstMatch.tap()
        XCTAssertTrue(comes { keep.value as? String == "1" })
        Thread.sleep(forTimeInterval: 3)
    }

    /// Each thing the iPhone holds, by name. All are looked for, and each that's missing is said.
    private func lookAtWhatIsKept(_ app: XCUIApplication, _ act: String) {
        continueAfterFailure = true
        defer { continueAfterFailure = false }
        picture("\(act)-home")
        keptFile(app)
        let keep = app.switches.matching(NSPredicate(format: "label CONTAINS %@", "Keep on this \(device)")).firstMatch
        XCTAssertTrue(reaches(keep, in: app) && keep.value as? String == "1", "\(act): the file is kept")
        picture("\(act)-kept-file")
        app.terminate()
        app.launch()
        app.buttons["tab-search"].tap()
        XCTAssertTrue(line("water", of: app).waitForExistence(timeout: 20), "\(act): the search that was made")
        picture("\(act)-searches")
        app.buttons["tab-home"].tap()
        openSettings(app)
        picture("\(act)-settings")
        XCTAssertTrue(reaches(one("photoBackup", of: app), in: app))
        one("photoBackup", of: app).tap()
        let backup = app.switches.matching(NSPredicate(format: "label CONTAINS 'Back up photos'")).firstMatch
        XCTAssertTrue(reaches(backup, in: app) && backup.value as? String == "1", "\(act): photo backup is on")
        XCTAssertTrue(says("Documents", app), "\(act): into its folder")
        XCTAssertTrue(reaches(one("backupStatus", of: app), in: app))
        Thread.sleep(forTimeInterval: 10)
        picture("\(act)-backup")
        goBack(app, from: "Photo backup")
        let look = app.buttons["Appearance"].firstMatch
        XCTAssertTrue(reaches(look, in: app, isAbove: true))
        look.tap()
        XCTAssertTrue(app.buttons["Light"].firstMatch.waitForExistence(timeout: 20))
        XCTAssertTrue(app.buttons["Light"].firstMatch.isSelected, "\(act): the look")
        goBack(app, from: "Appearance")
        goBack(app, from: "Settings")
        let files = XCUIApplication(bundleIdentifier: "com.apple.DocumentsApp")
        files.launch()
        let browse = files.tabBars.buttons["Browse"]
        if browse.waitForExistence(timeout: 10) { browse.tap(); browse.tap() }
        XCTAssertTrue(files.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH 'Nasby'")).firstMatch.waitForExistence(timeout: 20), "\(act): Nasby in Files")
        picture("\(act)-files")
        app.activate()
    }

    // ---------------------------------------------------------------- the steps

    enum Look: String, CaseIterable { case dark, light, largest, sideways }

    private func nas() throws -> URL {
        guard let nas = ProcessInfo.processInfo.environment["NASBY_TEST_URL"].flatMap(URL.init(string:)) else {
            throw XCTSkip("Set NASBY_TEST_URL to try this with a real Nasby")
        }
        return nas
    }

    /// For a test that doesn't leave the NAS as it was, whatever becomes of it.
    private func mayChange() throws {
        guard ProcessInfo.processInfo.environment["NASBY_TEST_MAY_CHANGE"] == "1" else {
            throw XCTSkip("This changes the NAS for good. Set NASBY_TEST_MAY_CHANGE=1 where it may")
        }
    }

    /// Skips where the NAS isn't as the test needs it: its owner has a name, or none yet, or (nil) it's from before they had one, and there's an account
    /// called that. It's asked by itself and not tried at its door, which locks after five wrong names.
    private func needs(named: Bool?, account: String? = nil) async throws {
        struct Door: Decodable { var needsPassword: Bool, named: Bool? }
        struct Account: Decodable { var name: String }
        let browser = Browser("The walk", at: try nas()), door: Door = try await browser.read("api/auth/state")
        if door.needsPassword { throw XCTSkip("Nobody has set this one up yet") }
        guard door.named == named else {
            throw XCTSkip(door.named.map { $0 ? "Its owner has a name already" : "Its owner has no name yet" } ?? "This one is from before accounts had switches")
        }
        guard let account else { return }
        try await browser.ask("api/login", ["password": password])
        let all: [Account]? = try? await browser.read("api/accounts")
        try await browser.ask("api/logout", [:])
        guard try XCTUnwrap(all).contains(where: { $0.name == account }) else {
            throw XCTSkip("There's no \(account) at this one. \(named == nil ? "Make that account first, with the second password" : "It's made with PEOPLE=1")")
        }
    }

    /// The app at its first screen, sent on to the NAS.
    private func connected(_ look: Look = .dark) throws -> XCUIApplication {
        let nas = try nas().absoluteString
        let app = XCUIApplication()
        app.launchArguments = ["-reset", "-look.mode", look == .light ? "light" : "dark"]
            + (look == .largest ? ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"] : [])
        XCUIDevice.shared.orientation = look == .sideways ? .landscapeLeft : .portrait
        app.launch()
        let address = app.textFields["address"]
        XCTAssertTrue(address.waitForExistence(timeout: 30))
        // The one it was at last stands there already
        if address.value as? String != nas { retype(nas, "address", of: app) }
        app.buttons["connect"].tap()
        // Where a test ended halfway, something may still be kept for the address it was at. Then the app asks whether this is the same Nasby as
        // that one. It's told no, and nothing is taken along
        let no = app.alerts.buttons["No, another one"]
        if comes({ no.exists || app.buttons["signin"].exists || app.textFields["profileName"].exists }), no.exists { answer(no) }
        return app
    }

    /// The owner by the password alone, or somebody else by their name as well.
    private func signIn(_ app: XCUIApplication, as name: String? = nil) throws {
        guard app.buttons["signin"].waitForExistence(timeout: 20) else { throw XCTSkip("Nobody has set this one up yet") }
        // Whoever was in last stands there already
        if name != nil || app.textFields["name"].exists { retype(name ?? "", "name", of: app) }
        typeIn("\(name == nil ? password : peoples)\n", "password", of: app)
        if name != nil, isHome(app) { turnDownSaving(app) }
    }

    /// Here where the page has it, or from Home by way of Settings.
    private func signOut(_ app: XCUIApplication, on name: String? = nil) {
        if app.buttons["settings"].exists { openSettings(app) }
        let out = app.buttons["Sign out"].firstMatch
        XCTAssertTrue(reaches(out, in: app))
        if let name { picture(name) }
        out.tap()
        answer(app.sheets.buttons["Sign out"].firstMatch)
        XCTAssertTrue(app.buttons["signin"].waitForExistence(timeout: 20))
        // The app tells the NAS behind the door. Closed before that, it would leave the session and the key there
        Thread.sleep(forTimeInterval: 2)
    }

    /// Taps the answer to a question until it's gone: while one still opens a tap is lost.
    private func answer(_ button: XCUIElement) {
        XCTAssertTrue(button.waitForExistence(timeout: 20))
        for _ in 0..<5 where button.exists {
            button.tap()
            if button.waitForNonExistence(timeout: 3) { return }
        }
    }

    /// Settings, from Home.
    private func openSettings(_ app: XCUIApplication) {
        app.buttons["settings"].tap()
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 20))
    }

    /// A moment after a name and a password were typed iOS asks whether to keep them, on a page of its own that lies over the app and takes every touch.
    private func turnDownSaving(_ app: XCUIApplication) {
        let no = app.buttons["Not Now"]
        if no.waitForExistence(timeout: 5) { answer(no) }
    }

    /// The NAS's settings, from Home.
    private func openNASSettings(_ app: XCUIApplication, _ name: String? = nil) {
        XCTAssertTrue(isHome(app))
        openSettings(app)
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'NAS settings'")).firstMatch
        XCTAssertTrue(reaches(row, in: app))
        if let name { picture("settings-\(name)-nas") }
        row.tap()
        XCTAssertTrue(app.navigationBars["NAS settings"].waitForExistence(timeout: 20))
        if let name { picture("nas-settings-\(name)") }
    }

    /// The whole list, in its order, with a look into Sharing and into Activity on the way, and out again.
    private func walkNASSettings(_ app: XCUIApplication, _ name: String, activity: () -> Void) {
        openNASSettings(app, name)
        for page in ["me", "drives", "filing", "photos", "ai", "accounts", "sharing", "security", "connections", "backups", "updates"] {
            let row = one("nasSettings-\(page)", of: app)
            XCTAssertTrue(reaches(row, in: app), "\(page), \(name)")
            guard let title = ["accounts": "Accounts", "sharing": "Sharing", "security": "Activity"][page] else { continue }
            if page == "security" { picture("nas-settings-\(name)-security") }
            row.tap()
            XCTAssertTrue(app.navigationBars[title].waitForExistence(timeout: 20), "\(title), \(name)")
            if page == "security" {
                XCTAssertTrue(comes { one("whatHappened", of: app).exists || app.buttons["Activity log"].firstMatch.exists }, name)
                picture("activity-\(name)")
                activity()
            } else if page == "accounts" {
                // The page is called what its row is, as in the web app
                XCTAssertTrue(one("addSomeone", of: app).waitForExistence(timeout: 20), name)
                picture("accounts-\(name)")
            } else {
                XCTAssertTrue(reaches(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Send from your phone'")).firstMatch, in: app), name)
                XCTAssertFalse(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Accounts'")).firstMatch.exists, name)
                picture("sharing-\(name)")
            }
            goBack(app, from: title)
        }
        XCTAssertFalse(one("nasSettings-people", of: app).exists)
        picture("nas-settings-\(name)-end")
        for title in ["NAS settings", "Settings"] { goBack(app, from: title) }
        signOut(app)
    }

    /// The page Activity is open at the log of who did what, and not at what changed. Whoever looks has just signed in.
    private func isLog(_ app: XCUIApplication) -> Bool {
        let tab = app.buttons["Activity log"].firstMatch
        return tab.waitForExistence(timeout: 20) && tab.isSelected && says("Signed in", app)
    }

    /// One's own account, from the name on top of Settings, once the NAS has said what's on it.
    private func openAccount(_ app: XCUIApplication, _ name: String? = nil) {
        XCTAssertTrue(isHome(app))
        openSettings(app)
        XCTAssertTrue(one("yourAccount", of: app).waitForExistence(timeout: 20))
        if let name { picture("settings-\(name)") }
        one("yourAccount", of: app).tap()
        XCTAssertTrue(app.navigationBars["Your account"].waitForExistence(timeout: 20))
        let row = one("mySignIns", of: app)
        // In large text it's further down
        if row.waitForExistence(timeout: 3) { XCTAssertTrue(comes { "\(row.label) \(row.value ?? "")".contains(/\d/) }, "How many sign-ins there are") }
        if let name { picture("account-\(name)") }
    }

    /// From one's own account to the address for a forgotten password, from there to the account that sends the codes, and back again.
    private func visitSending(_ app: XCUIApplication, _ name: String) {
        XCTAssertTrue(reaches(one("myReset", of: app), in: app), name)
        one("myReset", of: app).tap()
        XCTAssertTrue(app.navigationBars["Recovery email address"].waitForExistence(timeout: 20), name)
        picture(name)
        // On a small screen in large text it's further down, and not made before it comes near
        let intro = "emails a one-time code to your recovery address"
        XCTAssertTrue(says(intro, app) || reaches(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", intro)).firstMatch, in: app), name)
        XCTAssertTrue(reaches(one("recoverySending", of: app), in: app), name)
        picture("\(name)-row")
        one("recoverySending", of: app).tap()
        // In large text its bar has the short name, "Password reset"
        let bar = app.navigationBars.matching(NSPredicate(format: "identifier BEGINSWITH 'Password reset'")).firstMatch
        XCTAssertTrue(bar.waitForExistence(timeout: 20), name)
        picture("\(name)-sending")
        for title in [bar.identifier, "Recovery email address"] { goBack(app, from: title) }
    }

    /// Whether it comes to that in a while.
    private func comes(_ isSo: () -> Bool) -> Bool {
        for _ in 0..<100 {
            if isSo() { return true }
            Thread.sleep(forTimeInterval: 0.2)
        }
        return false
    }

    /// An iPhone on its side has the way back among its tabs.
    private func goBack(_ app: XCUIApplication, from title: String) {
        let low = app.buttons["back"], bar = app.navigationBars[title]
        XCTAssertTrue(bar.waitForExistence(timeout: 20), title)
        (low.exists ? low : bar.buttons.element(boundBy: 0)).tap()
    }

    private func one(_ name: String, of app: XCUIApplication) -> XCUIElement { app.descendants(matching: .any).matching(identifier: name).firstMatch }

    /// What says this and nothing else.
    private func line(_ words: String, of app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", words)).firstMatch
    }

    /// Whether these words come up, by themselves or among others.
    private func says(_ words: String, _ app: XCUIApplication) -> Bool {
        app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch.waitForExistence(timeout: 20)
    }

    /// Everybody's accounts but the owner's, from one's own.
    private func openPeople(_ app: XCUIApplication, _ name: String? = nil) {
        openAccount(app)
        press("otherPeople", app)
        XCTAssertTrue(one("addSomeone", of: app).waitForExistence(timeout: 20))
        if let name { picture("people-\(name)") }
    }

    /// The page behind the last row, where it's set in which folder they are.
    private func lookAtPrivateFolders(_ app: XCUIApplication, _ name: String) {
        press("privateFolders", app)
        XCTAssertTrue(app.collectionViews.firstMatch.waitForExistence(timeout: 20))
        // In large text what the page is for fills the screen, and what's under it isn't made before it comes into sight
        XCTAssertTrue(reaches(app.textFields.firstMatch, in: app))
        XCTAssertEqual(app.textFields.firstMatch.value as? String, "Users")
        picture("people-private-folders-\(name)")
        goBack(app, from: app.navigationBars.firstMatch.identifier)
    }

    /// Somebody's row in the list.
    private func person(_ name: String, _ app: XCUIApplication) -> XCUIElement { app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", name)).firstMatch }

    private func open(_ name: String, _ app: XCUIApplication) {
        XCTAssertTrue(reaches(person(name, app), in: app), name)
        person(name, app).tap()
        XCTAssertTrue(app.navigationBars[name].waitForExistence(timeout: 20), name)
        XCTAssertTrue(says("Signs in as", app))
    }

    private func press(_ name: String, _ app: XCUIApplication, isAbove: Bool = false) {
        XCTAssertTrue(reaches(one(name, of: app), in: app, isAbove: isAbove), name)
        // By its middle: on its side XCTest works out a point of its own for a card's row, and that tap opens nothing
        let row = one(name, of: app), isTyping = app.keyboards.count > 0
        row.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        // With the keyboard up XCTest can still have it where it was before the page moved, and then the tap goes beside it. That tap has it look again
        if isTyping, !row.waitForNonExistence(timeout: 3), row.isHittable { row.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap() }
    }

    /// What stands on a row, at its end too.
    private func says(_ words: String, at name: String, _ app: XCUIApplication) -> Bool {
        let row = one(name, of: app)
        return comes { row.exists && (row.label.contains(words) || (row.value as? String)?.contains(words) == true) }
    }

    /// A switch, by its knob: a tap on the words before that does nothing.
    private func flip(_ name: String, _ app: XCUIApplication, isAbove: Bool = false) {
        let one = app.switches[name].firstMatch
        XCTAssertTrue(reaches(one, in: app, isAbove: isAbove), name)
        let was = one.value as? String
        one.switches.firstMatch.tap()
        XCTAssertTrue(comes { one.value as? String != was }, name)
    }

    /// Taps something that asks first, and says yes, which is called the same.
    private func ask(_ title: String, _ detail: String, _ app: XCUIApplication) {
        let button = app.buttons[title].firstMatch
        XCTAssertTrue(reaches(button, in: app), title)
        button.tap()
        XCTAssertTrue(says(detail, app))
        picture("asks-\(title.lowercased().replacing(" ", with: "-"))")
        answer(app.sheets.buttons[title].firstMatch)
    }

    /// A password for somebody else, twice. iOS isn't to offer one of its own there, which it would keep on this iPhone.
    private func typeTheirPassword(_ word: String, _ app: XCUIApplication) {
        for name in ["New password", "Type it again"] {
            let field = app.secureTextFields[name]
            XCTAssertTrue(reaches(field, in: app))
            field.tap()
            XCTAssertFalse(offersPassword(app), "It's somebody else's")
            field.typeText(word)
        }
    }

    /// The 15th of the month after this one, in iOS's calendar. Says how the row names it: "Jan 15", which isn't to be parted at the end of a line.
    private func pickADayNextMonth(_ app: XCUIApplication) -> String {
        let next = app.buttons["Next Month"]
        XCTAssertTrue(next.waitForExistence(timeout: 20))
        next.tap()
        let month = Calendar.current.date(byAdding: .month, value: 1, to: .now) ?? .now
        let day = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", "\(month.formatted(.dateTime.month(.wide))) 15")).firstMatch
        XCTAssertTrue(day.waitForExistence(timeout: 20))
        day.tap()
        return "\(month.formatted(.dateTime.month(.abbreviated)))\u{00A0}15"
    }

    private func typeNewPassword(_ now: String, _ new: String, again: String, _ app: XCUIApplication) {
        for (words, name) in [(now, "Current password"), (new, "New password"), (again, "Type it again")] {
            let field = app.secureTextFields[name]
            XCTAssertTrue(reaches(field, in: app))
            field.tap()
            if name != "Current password", offersPassword(app) {
                app.buttons["xmark"].tap()
                field.tap()
            }
            field.typeText(words)
        }
    }

    /// What an authenticator shows for this key right now.
    private static func code(for key: String) -> String {
        let letters = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
        let bits = key.compactMap { letters.firstIndex(of: $0) }.flatMap { n in (0..<5).reversed().map { n >> $0 & 1 } }
        let secret = stride(from: 0, through: bits.count - 8, by: 8).map { at in UInt8(bits[at..<at + 8].reduce(0) { $0 << 1 | $1 }) }
        let half = withUnsafeBytes(of: UInt64(Date.now.timeIntervalSince1970 / 30).bigEndian) { Data($0) }
        let made = Array(HMAC<Insecure.SHA1>.authenticationCode(for: half, using: SymmetricKey(data: secret))), from = Int(made[19] & 15)
        return String(format: "%06d", (made[from..<from + 4].reduce(0) { $0 << 8 | Int($1) } & 0x7fff_ffff) % 1_000_000)
    }

    /// Home, with its cards. As those come in, its bar lets go of a button that's just being touched.
    private func isHome(_ app: XCUIApplication) -> Bool {
        app.buttons["tab-home"].waitForExistence(timeout: 30) && app.buttons["customizeHomeHere"].waitForExistence(timeout: 30)
    }

    /// Whether iOS offers a password in the place of the keyboard. While that comes in, it says that it's somewhere else than it is. And it takes no
    /// tap before it has stood there for a moment.
    private func offersPassword(_ app: XCUIApplication) -> Bool {
        let offer = app.buttons[Self.fromIOS]
        guard offer.waitForExistence(timeout: 5) else { return false }
        var still = 0
        for _ in 0..<50 where still < 8 {
            still = offer.frame.minY >= app.frame.midY ? still + 1 : 0
            Thread.sleep(forTimeInterval: 0.25)
        }
        return true
    }

    private func typeIn(_ words: String, _ name: String, of app: XCUIApplication) {
        let field = one(name, of: app)
        field.tap()
        field.typeText(words)
    }

    /// The same in the place of what's there. Of words that are longer than their box a tap reaches only those that are seen, so they go in turns.
    private func retype(_ words: String, _ name: String, of app: XCUIApplication) {
        let field = one(name, of: app)
        XCTAssertTrue(field.waitForExistence(timeout: 20))
        for n in 0..<5 {
            let was = field.value as? String ?? "", left = was == field.placeholderValue ? 0 : was.count
            if left == 0, n > 0 || words.isEmpty { break }
            field.coordinate(withNormalizedOffset: CGVector(dx: 0.98, dy: 0.5)).tap()
            if left > 0 { field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: left)) }
        }
        if !words.isEmpty { field.typeText(words) }
    }

    /// Whether the page can be scrolled to where this can be touched, above the keyboard and the row of tabs. It's looked for further down first, or further up when
    /// it `isAbove`.
    private func reaches(_ one: XCUIElement, in app: XCUIApplication, isAbove: Bool = false) -> Bool {
        var last: CGRect?
        for n in 0..<45 {
            let keys = app.keyboards.firstMatch, tabs = app.buttons["tab-home"], now = one.exists ? one.frame : nil
            // A row under the tabs counts as one that can be touched, and a tap there opens another tab. On its side an iPhone may have them elsewhere
            let floor = tabs.exists && tabs.frame.minY > app.frame.midY ? tabs.frame.minY : .infinity
            // Asked of something whose middle is off the screen, iOS can fail the test instead of saying no
            // Not right at an edge either: on the folding iPhone on its side that can fail it too
            let isInSight = now.map { app.frame.insetBy(dx: 12, dy: 12).contains(CGPoint(x: $0.midX, y: $0.midY)) } == true
            // What it suggests stands in a strip over the keys that isn't in their frame. At the end of the page nothing is left under that
            if let now, isInSight, one.isHittable, now.midY < floor, !keys.exists || now.maxY <= keys.frame.minY - (now == last ? 0 : 50) { return true }
            last = now
            // A list is another kind of view, and a wide page has two of them beside each other
            let lists = app.collectionViews.allElementsBoundByIndex.filter { $0.frame.height > 100 }
            let isShort = lists.isEmpty || keys.exists, goesUp = (n >= 30) != isAbove || now.map { $0.midY < app.frame.height / 6 } == true
            let way = goesUp ? (isShort ? [0.2, 0.38] : [0.3, 0.6]) : (isShort ? [0.3, 0.12] : [0.6, 0.3])
            for page in lists.isEmpty ? [app.scrollViews.firstMatch] : lists {
                let points = way.map { page.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: $0)) }
                points[0].press(forDuration: 0.05, thenDragTo: points[1])
            }
        }
        return false
    }

    private func picture(_ name: String) {
        let one = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        (one.name, one.lifetime) = (name, .keepAlways)
        add(one)
    }
}

/// A browser at the NAS beside the app, with a session of its own.
private struct Browser {
    let nas: URL, line: URLSession

    init(_ agent: String, at nas: URL) {
        let how = URLSessionConfiguration.ephemeral
        how.httpAdditionalHeaders = ["User-Agent": agent]
        (self.nas, line) = (nas, URLSession(configuration: how))
    }

    /// Throws for whatever the NAS turns down.
    @discardableResult
    func ask(_ path: String, _ body: [String: String]? = nil, by method: String = "POST") async throws -> Data { try await send(body == nil ? "GET" : method, path, body.map { try JSONEncoder().encode($0) }) }

    @discardableResult
    func send(_ method: String, _ path: String, _ body: Data? = nil) async throws -> Data {
        var req = URLRequest(url: nas.appending(path: path))
        (req.httpMethod, req.httpBody) = (method, body)
        if body != nil { req.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        let (data, reply) = try await line.data(for: req)
        guard (reply as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        return data
    }

    /// As the owner: an account that a test has made, if it's there still.
    func delete(_ name: String) async throws {
        struct Account: Decodable { var id: Int, name: String }
        let all: [Account] = try await read("api/accounts")
        for one in all where one.name == name { try await send("DELETE", "api/accounts/\(one.id)") }
    }

    func read<T: Decodable>(_ path: String) async throws -> T {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(T.self, from: try await ask(path))
    }
}
