import XCTest
@testable import Nasby

/// What the pages leave out when it would say nothing, or say it twice.
final class QuietPagesTests: XCTestCase {
    func testALoneGroupHasNoCardOfItsOwn() {
        func shows(_ n: Int, filtered: Bool = false, chosen: Bool = false, cutShort: Bool = false) -> Bool {
            ReviewScreen.showsGroups(n, filtered: filtered, chosen: chosen, cutShort: cutShort)
        }
        XCTAssertFalse(shows(1))
        XCTAssertTrue(shows(2))
        // The card holds the choice of what groups go by, and rejects a group too long to list
        XCTAssertTrue(shows(1, filtered: true))
        XCTAssertTrue(shows(1, chosen: true))
        XCTAssertTrue(shows(1, cutShort: true))
        XCTAssertFalse(shows(0, filtered: true, chosen: true, cutShort: true))
    }

    func testAnUnknownUseIsLeftOutOnlyWhereThePageSaysWhy() {
        XCTAssertFalse(TasksView.showsUse(isKnown: false, workerOk: false))
        XCTAssertTrue(TasksView.showsUse(isKnown: false, workerOk: true))
        XCTAssertTrue(TasksView.showsUse(isKnown: true, workerOk: false))
    }

    func testTheRecycleTileStaysOnlyWithANumber() {
        XCTAssertEqual(AnalyticsView.binTile(bytes: nil, looks: true), .none)
        XCTAssertEqual(AnalyticsView.binTile(bytes: 0, looks: true), .says)
        XCTAssertEqual(AnalyticsView.binTile(bytes: 5, looks: false), .says)
        XCTAssertEqual(AnalyticsView.binTile(bytes: 5, looks: true), .leads)
    }

    func testTheWayToTheTrashNeedsSomethingInIt() {
        XCTAssertFalse(CleanupView.hasTrash(.init(files: 0, bytes: 0)))
        XCTAssertTrue(CleanupView.hasTrash(.init(files: 1, bytes: 0)))
    }

    func testTheDayIsSaidOnlyBesideAChipThatCountsDays() {
        let day = Date(timeIntervalSince1970: 1_800_000_000)
        let reminder = "reminds you 30 days ahead"
        XCTAssertEqual(DuePieces.when(day, daysLeft: 4, reminder: reminder), "\(DueChip.date(day)) · \(reminder)")
        XCTAssertEqual(DuePieces.when(day, daysLeft: 4, reminder: nil), DueChip.date(day))
        XCTAssertEqual(DuePieces.when(day, daysLeft: 90, reminder: reminder), reminder)
        XCTAssertEqual(DuePieces.when(day, daysLeft: -1, reminder: nil), "")
    }
}
