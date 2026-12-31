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

    func testTheMemoryBarHasTheFiveBiggestPartsTheOthersAsOneAndWhatIsLeft() {
        let parts = [70, 60, 50, 40, 30, 20, 10].map { TaskPart(name: "p\($0)", cpu: nil, mem: Int64($0)) }
        let memory = TasksView.memory(parts, used: 280, total: 1000)
        XCTAssertEqual(memory.bar.map(\.name), ["p70", "p60", "p50", "p40", "p30", "Smaller parts", "Free"])
        XCTAssertEqual(memory.bar.map(\.bytes), [70, 60, 50, 40, 30, 30, 720])
        XCTAssertEqual(memory.looks, [.ranked(0), .ranked(1), .ranked(2), .ranked(3), .ranked(4), .unmeasured, .unmeasured])
        XCTAssertEqual(memory.used, 280)
        XCTAssertEqual(memory.total, 1000)
    }

    func testTheMemoryBarWithoutTheNASsTotalOrAPartsFigure() {
        let parts = [TaskPart(name: "a", cpu: 1, mem: 30), TaskPart(name: "b", cpu: nil, mem: nil)]
        for total in [nil, Int64(0)] {
            let memory = TasksView.memory(parts, used: nil, total: total)
            XCTAssertEqual(memory.bar.map(\.name), ["a"])
            XCTAssertEqual(memory.looks, [.ranked(0), nil])
            XCTAssertEqual(memory.used, 30)
            XCTAssertNil(memory.total)
        }
        // Parts that add up to more than the NAS has leave no free end
        XCTAssertEqual(TasksView.memory(parts, used: 30, total: 20).bar.map(\.name), ["a"])
    }

    /// Six pieces, 1.5 GB of them, on a NAS with this much memory and a bar this wide.
    private func fitted(_ total: Int64?, in width: CGFloat) -> TasksView.Fitted {
        let parts = [400, 330, 285, 240, 100, 181].map { TaskPart(name: "p\($0)", cpu: nil, mem: Int64($0) << 20) }
        return TasksView.fit(TasksView.memory(parts, used: 1536 << 20, total: total), in: width)
    }

    func testPartsTooThinToTellApartAreOnePlainPieceAtTheTrueWidth() {
        let bar = fitted(64 << 30, in: 370)
        XCTAssertTrue(bar.isPlain)
        XCTAssertEqual(bar.parts.map(\.look), [.own, .free])
        XCTAssertEqual(bar.widths[0], 370 * 1.5 / 64, accuracy: 0.001)
        XCTAssertEqual(bar.widths[0] + 2 + bar.widths[1], 370, accuracy: 0.001)
    }

    func testPartsThatFitFillExactlyTheTrueWidthWithTheirGaps() {
        let bar = fitted(16 << 30, in: 370)
        XCTAssertFalse(bar.isPlain)
        XCTAssertEqual(bar.parts.count, 7)
        XCTAssertTrue(bar.widths.allSatisfy { $0 >= 3 })
        XCTAssertEqual(bar.widths.dropLast().reduce(0, +) + 2 * 5, 370 * 1.5 / 16, accuracy: 0.001)
        XCTAssertEqual(bar.widths.reduce(0, +) + 2 * 6, 370, accuracy: 0.001)
    }

    func testTheMemoryBarIsAllNasbyWithoutATotal() {
        let bar = fitted(nil, in: 370)
        XCTAssertFalse(bar.isPlain)
        XCTAssertEqual(bar.parts.count, 6)
        XCTAssertEqual(bar.widths.reduce(0, +) + 2 * 5, 370, accuracy: 0.001)
    }

    func testAShareTooSmallToSeeIsStillThreePoints() {
        let memory = TasksView.memory([TaskPart(name: "a", cpu: nil, mem: 1)], used: 1, total: 64 << 30)
        XCTAssertEqual(TasksView.fit(memory, in: 370).widths.first, 3)
        // Nothing is drawn before the width is known
        XCTAssertEqual(TasksView.fit(memory, in: 0).widths, [])
    }
}
