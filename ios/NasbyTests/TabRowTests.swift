import SwiftUI
import XCTest
@testable import Nasby

/// The row of tabs at the foot of the pages: how low it stands on each iPhone, and what a tab does when it's tapped.
@MainActor
final class TabRowTests: XCTestCase {
    private func place(_ wide: CGFloat, _ high: CGFloat, clear inset: CGFloat, holes: [CGRect] = []) -> TabFoot.Place {
        TabFoot.Ground(screen: CGSize(width: wide, height: high), inset: inset, holes: holes).place(isLow: high < wide)
    }

    func testTheRowReachesIntoWhatIOSKeepsClearForItsLine() {
        let upright = place(402, 874, clear: 34)
        XCTAssertEqual(upright.height, 48)
        XCTAssertEqual(upright.around, EdgeInsets(top: 0, leading: 0, bottom: 20, trailing: 0))
        XCTAssertEqual(upright.room, 34, "14 less than its height")
        XCTAssertFalse(upright.isAtTheEdge)
        XCTAssertFalse(upright.isSlim)
        let sideways = place(874, 402, clear: 21)
        XCTAssertEqual(sideways.height, 37, "a name beside its icon")
        XCTAssertTrue(sideways.isSlim)
        XCTAssertEqual(sideways.around.bottom, 11)
        XCTAssertEqual(sideways.room, 27)
        let homeButton = place(375, 667, clear: 0)
        XCTAssertEqual(homeButton.around.bottom, 0)
        XCTAssertEqual(homeButton.room, 48)
    }

    /// An iPhone Duo is wide enough for a name beside its icon however it's held, and every other iPhone isn't.
    func testOnADuoTheRowIsSlimHoweverItsHeld() {
        for (wide, high) in [(466, 678), (678, 466), (951, 669), (669, 951)] as [(CGFloat, CGFloat)] {
            let row = TabFoot.Ground(screen: CGSize(width: wide, height: high), inset: 34).place(isLow: high < 500)
            XCTAssertTrue(row.isSlim, "\(wide)")
            XCTAssertEqual(row.room, 14, "\(wide): the page gets the rest")
            XCTAssertEqual(row.isAcross, wide > high)
        }
        for wide in [375, 402, 440] as [CGFloat] { XCTAssertFalse(place(wide, 900, clear: 34).isSlim, "\(wide)") }
    }

    /// To the screen's edge, or to a clock in the same line. Where neither the clock nor a camera is at the top, the bar may
    /// stand higher.
    func testHowFarAPagesBarRuns() {
        let turned = place(678, 466, clear: 82, holes: [CGRect(x: 611.7, y: 399.7, width: 37, height: 37), CGRect(x: 594, y: 384, width: 84, height: 82)])
        XCTAssertEqual(turned.bar, 678)
        XCTAssertTrue(turned.isFreeAtTop)
        let folded = place(466, 678, clear: 34, holes: [CGRect(x: 399.7, y: 29.3, width: 37, height: 37), CGRect(x: 266, y: 0, width: 200, height: 82)])
        XCTAssertEqual(folded.bar, 266)
        XCTAssertFalse(folded.isFreeAtTop)
        let open = TabFoot.Ground(screen: CGSize(width: 951, height: 669), inset: 34, holes: [CGRect(x: 807, y: 0, width: 144, height: 82)]).place(isLow: false)
        XCTAssertEqual(open.bar, 807)
        XCTAssertFalse(open.isFreeAtTop)
        XCTAssertEqual(place(402, 874, clear: 34).bar, 402)
        // The camera in the other corner at the top stands before the bar, and not behind it
        let other = place(678, 466, clear: 34, holes: [CGRect(x: 29.3, y: 29.3, width: 37, height: 37), CGRect(x: 0, y: 0, width: 84, height: 82)])
        XCTAssertEqual(other.bar, 678)
        XCTAssertFalse(other.isFreeAtTop)
    }

    /// A folded iPhone Duo on its side, as iOS 27.3 tells of it. With the camera at the foot of the screen, the tabs stand
    /// under it.
    func testUnderTheCameraOfAFoldedDuo() {
        let camera = CGRect(x: 611.7, y: 399.7, width: 37, height: 37), corner = CGRect(x: 594, y: 384, width: 84, height: 82)
        let low = place(678, 466, clear: 82, holes: [camera, corner])
        XCTAssertTrue(low.isAtTheEdge)
        XCTAssertEqual(466 - low.height, camera.maxY + 1, accuracy: 0.1, "right under the camera")
        XCTAssertEqual(low.around.bottom, 0)
        XCTAssertGreaterThan(low.around.leading, 0, "clear of the screen's round corners")
        XCTAssertEqual(low.room, low.height - 82, accuracy: 0.1, "it stands lower than what iOS keeps clear")
        XCTAssertEqual(low.beside.trailing, 84, accuracy: 0.1, "a strip above the row ends before the camera")
        XCTAssertEqual(low.beside.leading, 0)
        // The same on the other side
        let mirrored = place(678, 466, clear: 82, holes: [camera, corner].map { CGRect(x: 678 - $0.maxX, y: $0.minY, width: $0.width, height: $0.height) })
        XCTAssertEqual(mirrored.height, low.height, accuracy: 0.1)
        XCTAssertEqual(mirrored.beside.leading, 84, accuracy: 0.1)
        XCTAssertEqual(mirrored.beside.trailing, 0)
    }

    func testACameraElsewhereChangesNothingAtTheFoot() {
        func foot(_ wide: CGFloat, _ high: CGFloat, clear inset: CGFloat, holes: [CGRect] = []) -> [CGFloat] {
            let row = place(wide, high, clear: inset, holes: holes)
            return [row.height, row.lower, row.around.bottom, row.around.leading, row.room, row.beside.leading, row.beside.trailing, row.isAtTheEdge ? 1 : 0]
        }
        // The camera at the top, folded on its side the other way and upright
        XCTAssertEqual(foot(678, 466, clear: 34, holes: [CGRect(x: 29.3, y: 29.3, width: 37, height: 37), CGRect(x: 0, y: 0, width: 84, height: 82)]),
                       foot(678, 466, clear: 34))
        XCTAssertEqual(foot(466, 678, clear: 34, holes: [CGRect(x: 399.7, y: 29.3, width: 37, height: 37), CGRect(x: 266, y: 0, width: 200, height: 82)]),
                       foot(466, 678, clear: 34))
        // Something in the middle of the foot, or a camera with no room under it: the row stays above what's kept clear
        XCTAssertEqual(foot(678, 466, clear: 82, holes: [CGRect(x: 320, y: 400, width: 37, height: 37)]), foot(678, 466, clear: 82))
        XCTAssertEqual(foot(678, 466, clear: 82, holes: [CGRect(x: 611, y: 420, width: 37, height: 37)]), foot(678, 466, clear: 82))
        // While an iPhone turns, iOS tells of the camera where it was: upright there's no room for the names under it
        XCTAssertFalse(place(466, 678, clear: 82, holes: [CGRect(x: 399, y: 611, width: 37, height: 37)]).isAtTheEdge)
    }

    /// Tabs with longer names get more of the width, all with the same room around them. Too long together, each gives way
    /// by its share.
    func testTabsShareTheWidth() {
        XCTAssertEqual(EvenRow.widths([60, 100, 80], in: 300), [80, 120, 100])
        XCTAssertEqual(EvenRow.widths([100, 300], in: 200), [50, 150])
    }

    func testACountAsThereIsRoomForIt() {
        XCTAssertEqual([1, 99, 100, 12_345].map(TabRow.short), ["1", "99", "99+", "99+"])
    }

    /// Two pages may ask for it, one over the other: the row comes back when neither does any more.
    func testTheRowIsAwayWhileAPageAsksForIt() {
        let row = TabRowState(), one = UUID(), other = UUID()
        XCTAssertFalse(row.isHidden)
        row.hide(true, for: one)
        row.hide(true, for: other)
        row.hide(false, for: one)
        XCTAssertTrue(row.isHidden)
        row.hide(false, for: other)
        row.hide(false, for: other)
        XCTAssertFalse(row.isHidden)
    }

    func testEachTabKeepsItsOwnPages() {
        let routers = Routers()
        routers["home"].push(.settings)
        XCTAssertEqual(routers["home"].path.count, 1)
        XCTAssertTrue(routers["browse"].path.isEmpty)
        XCTAssertIdentical(routers["home"], routers["home"])
    }

    /// The open tab tapped once more takes its page back to the top: the page, not a strip of pictures in it, nor what
    /// lies hidden under it.
    func testTheListThatGoesBackToTheTopIsThePages() throws {
        func list(_ frame: CGRect, content: CGFloat) -> UIScrollView {
            let one = UIScrollView(frame: frame)
            one.contentSize = CGSize(width: frame.width, height: content)
            return one
        }
        let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 400, height: 800))
        window.isHidden = false
        defer { window.isHidden = true }
        let hidden = list(window.bounds, content: 3000), page = list(window.bounds, content: 3000)
        hidden.isHidden = true
        let strip = list(CGRect(x: 0, y: 100, width: 400, height: 90), content: 90)
        page.addSubview(strip)
        window.addSubview(page)
        window.addSubview(hidden)
        XCTAssertEqual(ToTop.lists(in: window), [page])
        page.contentSize.height = 500
        XCTAssertEqual(ToTop.lists(in: window), [], "nothing to scroll")
    }

    /// A page in columns has a list in each: all of them go. What's under another page stays as it was left.
    func testEveryColumnGoesBackToTheTop() throws {
        let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 900, height: 600))
        window.isHidden = false
        defer { window.isHidden = true }
        func list(_ x: CGFloat, _ width: CGFloat) -> UIScrollView {
            let one = UIScrollView(frame: CGRect(x: x, y: 0, width: width, height: 600))
            one.contentInsetAdjustmentBehavior = .never
            one.contentSize = CGSize(width: width, height: 3000)
            one.contentOffset.y = 700
            window.addSubview(one)
            return one
        }
        let under = list(0, 900), columns = [list(0, 450), list(450, 450)]
        XCTAssertEqual(Set(ToTop.lists(in: window)), Set(columns))
        UIView.performWithoutAnimation { ToTop.go(in: window) }
        for _ in 0..<40 where columns.contains(where: { $0.contentOffset.y > 0 }) { RunLoop.main.run(until: .now + 0.05) }
        XCTAssertEqual(columns.map(\.contentOffset.y), [0, 0])
        XCTAssertEqual(under.contentOffset.y, 700)
    }

    /// The open tab, tapped once more, goes back to its first page, or to the last one on the way that mustn't be left: what was
    /// changed on it and isn't saved would be gone without a word.
    func testTheOpenTabStopsAtAPageThatMustNotBeLeft() {
        let pages = Router()
        XCTAssertEqual(pages.wayBack, 0)
        for _ in 0..<4 { pages.push(.settings) }
        pages.hold(true, at: 2)
        XCTAssertEqual(pages.wayBack, 2, "two pages were opened from it")
        pages.hold(true, at: 4)
        XCTAssertEqual(pages.wayBack, 4)
        pages.hold(false, at: 4)
        XCTAssertEqual(pages.wayBack, 2)
        pages.path.removeLast(3)
        XCTAssertEqual(pages.wayBack, 0, "it has been left")
    }

    private func low(back: (() -> Void)?) -> TabRow {
        let place = TabFoot.Ground(screen: CGSize(width: 874, height: 402), inset: 21).place(isLow: true)
        return TabRow(items: ["home", "browse", "search"].map { TabRow.Item(id: $0, title: $0, icon: "house") }, open: "home", place: place, back: back) { _ in }
    }

    /// Under a low row lies what iOS keeps for its line. The tabs are drawn over that and can be tapped down there.
    func testALowRowIsAsHighAsWhatItTakes() throws {
        let row = low(back: nil), host = UIHostingController(rootView: row)
        XCTAssertEqual(row.place.around.bottom, 11)
        XCTAssertEqual(host.sizeThatFits(in: CGSize(width: 874, height: 1000)).height, 48, accuracy: 0.5)
    }
}
