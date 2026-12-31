import XCTest
@testable import Nasby

/// Automatic: Nasby sizing itself to the NAS, as Tasks and Settings say it.
final class AutomaticTests: XCTestCase {
    private func control(_ cpu: Int, auto: Bool?, fit: Int? = 75, files: Int? = 3) -> TaskControl {
        TaskControl(paused: false, pausedUntil: nil, nightAll: false, night: [23, 7], isNight: false, cpu: cpu, cpuAuto: auto, cpuFit: fit, files: files)
    }

    /// As the NAS reports it: a little under the size it's sold as.
    private let eightGB = Int64(8_267_812_864)

    func testTheLineForAutomaticSaysWhatFitsThisNAS() {
        XCTAssertEqual(TasksView.automaticLine(control(75, auto: true), cores: 4, memTotal: eightGB),
                       "Set for this NAS, 4 cores and 8 GB: reads 3 files at once, and uses 75% of the processor.")
        XCTAssertEqual(TasksView.automaticLine(control(100, auto: true, fit: 100, files: 1), cores: 1, memTotal: nil),
                       "Set for this NAS, 1 core: reads one file at a time, and uses the whole processor.")
    }

    func testTheLineForAShareOfOnesOwnSaysWhatNasbyWouldTake() {
        XCTAssertEqual(TasksView.automaticLine(control(50, auto: false), cores: 4, memTotal: eightGB),
                       "You chose 50% of the processor. For this NAS, 4 cores and 8 GB, Nasby would take 75% of the processor.")
        XCTAssertEqual(TasksView.automaticLine(control(100, auto: false, fit: 50), cores: 2, memTotal: 0),
                       "You chose the whole processor. For this NAS, 2 cores, Nasby would take 50% of the processor.")
    }

    func testMemoryIsSaidInTheSizePeopleKnow() {
        func gb(_ size: Double) -> Int { TasksView.usualGB(Int64(size * 1_073_741_824)) }
        XCTAssertEqual([0.9, 1.9, 3.8, 7.7, 8, 9.6, 15.5, 31.3, 62.5, 125.8, 503].map(gb), [1, 2, 4, 8, 8, 10, 16, 32, 64, 128, 512])
        XCTAssertEqual(gb(700), 700)
    }

    func testANASFromBeforeAutomaticIsShownAsBefore() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let old = try decoder.decode(TaskControl.self, from: Data(#"{"paused":false,"paused_until":0,"night_all":false,"night":[23,7],"is_night":false,"cpu":50}"#.utf8))
        XCTAssertNil(TasksView.automaticLine(old, cores: 4, memTotal: eightGB))
        XCTAssertEqual(TasksView.shares(old).map(\.value), [25, 50, 75, 100])
        XCTAssertEqual(TasksView.chosen(old), 50)
        var now = old
        TasksView.take(25, &now)
        XCTAssertEqual(now.cpu, 25)
        XCTAssertNil(now.cpuAuto)
    }

    func testAutomaticIsTheFirstChoiceAndIsSentByName() {
        XCTAssertEqual(TasksView.shares(control(75, auto: true)).map(\.label),
                       ["Automatic", "25% of the processor", "50% of the processor", "75% of the processor", "the whole processor"])
        XCTAssertEqual(TasksView.chosen(control(75, auto: true)), TasksView.automatic)
        XCTAssertEqual(TasksView.chosen(control(75, auto: false)), 75)
        XCTAssertEqual(TasksView.sent(TasksView.automatic), ["cpu": "auto"])
        XCTAssertEqual(TasksView.sent(50), ["cpu": 50])
        var now = control(50, auto: false)
        TasksView.take(TasksView.automatic, &now)
        XCTAssertEqual(now.cpu, 75)
        XCTAssertEqual(now.cpuAuto, true)
        TasksView.take(75, &now)
        XCTAssertEqual(now.cpuAuto, false)
    }

    // ---------------------------------------------------------------- Files to read at once

    func testAnEmptiedFieldIsAutomatic() {
        var unsaved = UnsavedSettings()
        unsaved.type("", for: "extract_workers", in: 1...16, from: .i(5), mayBeEmpty: true)
        XCTAssertTrue(unsaved.unfinished.isEmpty)
        XCTAssertEqual(unsaved.send(), ["extract_workers": .null])
        XCTAssertTrue(unsaved.settle(with: ["extract_workers": .null], saved: true))
        XCTAssertTrue(unsaved.edits.isEmpty)
        XCTAssertTrue(unsaved.typed.isEmpty)
    }

    func testAFieldLeftEmptyIsNotSent() {
        var unsaved = UnsavedSettings()
        unsaved.type("", for: "extract_workers", in: 1...16, from: .null, mayBeEmpty: true)
        unsaved.set("scan_interval_min", .i(30), from: .i(15))
        XCTAssertEqual(unsaved.send(), ["scan_interval_min": 30])
        // Typed and taken out again
        unsaved = UnsavedSettings()
        unsaved.type("4", for: "extract_workers", in: 1...16, from: .null, mayBeEmpty: true)
        XCTAssertEqual(unsaved.edits, ["extract_workers": 4])
        unsaved.type("", for: "extract_workers", in: 1...16, from: .null, mayBeEmpty: true)
        XCTAssertTrue(unsaved.edits.isEmpty)
    }

    func testOnANASFromBeforeAutomaticAnEmptiedFieldIsUnfinished() {
        var unsaved = UnsavedSettings()
        unsaved.type("", for: "extract_workers", in: 1...16, from: .i(4))
        XCTAssertEqual(unsaved.unfinished, ["extract_workers"])
        XCTAssertTrue(unsaved.send().isEmpty)
    }

    func testWhatAutomaticReadsComesWithTheSettings() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let new = try decoder.decode(NasSettings.self, from: Data(#"{"values":{"extract_workers":null},"extract_workers_fit":3}"#.utf8))
        XCTAssertEqual(new.extractWorkersFit, 3)
        XCTAssertEqual(new.values["extract_workers"], .null)
        let old = try decoder.decode(NasSettings.self, from: Data(#"{"values":{"extract_workers":4}}"#.utf8))
        XCTAssertNil(old.extractWorkersFit)
    }
}
