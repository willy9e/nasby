import SwiftUI
import XCTest
@testable import Nasby

/// The squid that stands where a spinning circle would turn.
@MainActor
final class SquidTests: XCTestCase {
    private func points(_ path: Path) -> [CGPoint] { SquidPose.evenly(600, along: path) }

    func testAtRestItIsTheLogo() {
        let pose = SquidPose()
        XCTAssertEqual(pose.body(size: 72, travel: 46).tx, 0, accuracy: 1e-9)
        XCTAssertEqual(pose.body(size: 72, travel: 46).ty, 0, accuracy: 1e-9)
        for (arm, mine) in pose.arms.enumerated() {
            let logo = points(MarkArm(arm: arm).path(in: CGRect(x: 0, y: 0, width: 512, height: 512)))
            for point in mine {
                XCTAssertLessThan(logo.map { hypot($0.x - point.x, $0.y - point.y) }.min()!, 1.5, "arm \(arm)")
            }
            XCTAssertEqual(mine.last!.y, [410, 452, 432][arm], accuracy: 0.01)
            XCTAssertEqual(mine.first!.y, 280, accuracy: 0.01)
        }
    }

    func testItLeansTheWayItMoves() {
        // Through the middle to the right, and back through it to the left
        for (phase, way) in [(0.0, 1.0), (Double.pi, -1.0)] {
            let pose = SquidPose(phase: phase, amount: 1), body = pose.body(size: 72, travel: 46)
            let head = CGPoint(x: 256, y: 38).applying(body), mouth = CGPoint(x: 256, y: 304).applying(body)
            XCTAssertGreaterThan((head.x - mouth.x) * way, 0)
            // Its arms trail behind
            XCTAssertLessThan((pose.arms[1].last!.x - 256) * way, 0)
        }
    }

    func testAPullStretchesTheArms() {
        let rest = SquidPose().arms, pulled = SquidPose(pull: 1).arms
        for arm in 0..<3 {
            XCTAssertEqual(pulled[arm].first!.y, rest[arm].first!.y, accuracy: 0.01)
            XCTAssertEqual(pulled[arm].last!.y - rest[arm].last!.y, 46, accuracy: 4)
        }
    }

    func testAChangeOfMoodEasesIn() {
        var pose = SquidPose(amount: 1)
        pose.step(1.0 / 60, want: 0, period: 4.2)
        XCTAssertGreaterThan(pose.amount, 0.85)
        for _ in 0..<120 { pose.step(1.0 / 60, want: 0, period: 4.2) }
        XCTAssertLessThan(pose.amount, 0.001)
    }

    func testTheMoods() {
        XCTAssertEqual(Squid.Mood.swimming.period, 4.2)
        XCTAssertEqual(Squid.Mood.drifting.period, 8.5)
        XCTAssertEqual(Squid.Mood.still.amount, 0)
    }

    /// Reduce Motion can't be turned on from a test: the pose it draws is the one with no swimming in it.
    func testWithoutSwimmingItDoesNotMove() {
        var pose = SquidPose()
        let before = pose.arms
        pose.step(0.05, want: 0, period: 4.2)
        XCTAssertEqual(pose.arms, before)
        XCTAssertEqual(pose.body(size: 72, travel: 46).tx, 0, accuracy: 1e-9)
    }

    func testAGrayAccentGivesGrayArms() {
        for hex in Theme.arms(loose: 0x6a6a6a, dark: false) {
            let parts = [16, 8, 0].map { Int(hex >> $0 & 255) }
            XCTAssertLessThan(parts.max()! - parts.min()!, 12)
        }
    }

    // ---------------------------------------------------------------- the pull

    private func window(_ controller: UIViewController) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = controller
        window.makeKeyAndVisible()
        return window
    }

    private func squids(in view: UIView) -> [PulledSquid.Holder] {
        ((view as? PulledSquid.Holder).map { [$0] } ?? []) + view.subviews.flatMap { squids(in: $0) }
    }

    func testTheCircleIsHiddenAndTheListLetGo() throws {
        let page = UIViewController(), window = try window(page)
        defer { window.isHidden = true; window.rootViewController = nil }
        let probe = PullProbe()
        probe.frame = page.view.bounds
        weak var gone: UIScrollView?
        let control = UIRefreshControl()
        autoreleasepool {
            let list = UITableView(frame: page.view.bounds)
            list.refreshControl = control
            page.view.addSubview(probe)
            page.view.addSubview(list)
            gone = list
            XCTAssertIdentical(PullProbe.list(near: probe), list)
            probe.look()
            XCTAssertEqual(control.tintColor, .clear)
            XCTAssertEqual(squids(in: control).count, 1)
            probe.look()                                        // a second look adds no second squid
            XCTAssertEqual(squids(in: control).count, 1)

            probe.removeFromSuperview()
            XCTAssertNotEqual(control.tintColor, .clear)
            XCTAssertTrue(squids(in: control).isEmpty)
            list.refreshControl = nil
            list.removeFromSuperview()
        }
        XCTAssertNil(gone)
    }

    func testAPageWithoutAListIsLeftAlone() throws {
        let page = UIViewController(), window = try window(page)
        defer { window.isHidden = true; window.rootViewController = nil }
        let probe = PullProbe()
        probe.frame = page.view.bounds
        page.view.addSubview(probe)
        XCTAssertNil(PullProbe.list(near: probe))
        probe.look()
    }

    private struct Page: View {
        var kind: Int

        var body: some View {
            NavigationStack {
                Group {
                    switch kind {
                    case 0: List(0..<30, id: \.self) { Text("Row \($0)") }
                    case 1: Form { ForEach(0..<30, id: \.self) { Text("Row \($0)") } }
                    default: ScrollView { Text(String(repeating: "Line\n", count: 60)) }
                    }
                }
                .pulledDown {}
            }
        }
    }

    /// Lists, forms and plain scrolling pages, as SwiftUI builds them.
    func testThePagesOwnListIsFound() async throws {
        for kind in 0..<3 {
            let window = try window(UIHostingController(rootView: Page(kind: kind).environment(Session()).themed()))
            defer { window.isHidden = true; window.rootViewController = nil }
            for _ in 0..<30 where squids(in: window).isEmpty { try await Task.sleep(for: .milliseconds(100)) }
            let squid = try XCTUnwrap(squids(in: window).first, "kind \(kind)")
            let control = try XCTUnwrap(squid.superview as? UIRefreshControl, "kind \(kind)")
            XCTAssertEqual(control.tintColor, .clear)
        }
    }
}
