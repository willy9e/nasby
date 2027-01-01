import XCTest

/// The date and the place of several photos at once, changed by hand and undone. NASBY_TEST_URL says where the Nasby is (dev/test_server.py).
@MainActor
final class PhotoDetailsUITests: XCTestCase {
    private let app = XCUIApplication()

    override func setUp() async throws { continueAfterFailure = false }

    /// The two stand close under the map, and the lower one used to take what was meant for the upper.
    func testRemovingThePlaceIsNotGoingBackToTheCameras() throws {
        try openPhotos()
        pick(["Jun 15", "Jun 10", "Jun 5"])
        ask("Place…")
        let none = app.buttons["editNone"], back = app.buttons["editBack"]
        XCTAssertTrue(none.waitForExistence(timeout: 15))
        XCTAssertFalse(none.frame.insetBy(dx: 0, dy: 0.5).intersects(back.frame), "\(none.frame) \(back.frame)")
        press(none)
        says("Place removed from 3 photos")
        press(app.buttons["Undo"].firstMatch)
    }

    func testMovingTheDatesOfSeveralAndUndo() throws {
        try openPhotos()
        pick(["Jun 15", "Jun 10", "Jun 5"])
        ask("Date and time…")
        press(app.buttons["A day later"])
        press(app.buttons["Save"].firstMatch)
        says("Date changed for 3 photos")
        for day in ["Jun 16", "Jun 11", "Jun 6"] { XCTAssertTrue(photo(day).waitForExistence(timeout: 20), day) }
        XCTAssertFalse(photo("Jun 15").exists)
        press(app.buttons["Undo"].firstMatch)
        for day in ["Jun 15", "Jun 10", "Jun 5"] { XCTAssertTrue(photo(day).waitForExistence(timeout: 20), day) }
        XCTAssertFalse(photo("Jun 16").exists)
    }

    private func press(_ one: XCUIElement, _ wait: TimeInterval = 20) {
        XCTAssertTrue(one.waitForExistence(timeout: wait), "\(one)")
        one.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
    }

    private func photo(_ day: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Photo, \(day), 2026")).firstMatch
    }

    private func says(_ words: String) {
        let said = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
        let isSaid = said.waitForExistence(timeout: 10)
        let picture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        (picture.name, picture.lifetime) = (words, .keepAlways)
        add(picture)
        XCTAssertTrue(isSaid, words)
    }

    private func pick(_ days: [String]) {
        press(app.buttons["photoOptions"].firstMatch)
        press(app.buttons["Select"].firstMatch)
        sleep(1)
        for day in days { press(photo(day)) }
    }

    private func ask(_ what: String) {
        press(app.buttons["photosBulkMore"].firstMatch)
        press(app.buttons[what].firstMatch)
        sleep(2)
    }

    private func openPhotos() throws {
        guard let nas = ProcessInfo.processInfo.environment["NASBY_TEST_URL"] else { throw XCTSkip("Needs a Nasby of its own: NASBY_TEST_URL") }
        app.launchArguments = ["-reset"]
        app.launch()
        let address = app.textFields["address"]
        XCTAssertTrue(address.waitForExistence(timeout: 30))
        if address.value as? String != nas {
            address.coordinate(withNormalizedOffset: CGVector(dx: 0.98, dy: 0.5)).tap()
            address.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 80) + nas)
        }
        press(app.buttons["connect"])
        let password = app.secureTextFields["password"]
        XCTAssertTrue(password.waitForExistence(timeout: 30))
        password.tap()
        password.typeText("Correct-Horse-42-Battery\n")
        let no = app.buttons["Not Now"]
        if no.waitForExistence(timeout: 6) { press(no) }
        press(app.buttons["tab-photos"].exists ? app.buttons["tab-photos"] : app.buttons["Photos"].firstMatch, 30)
        XCTAssertTrue(photo("Jun 15").waitForExistence(timeout: 30))
    }
}
