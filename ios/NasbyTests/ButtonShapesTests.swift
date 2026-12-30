import SwiftUI
import XCTest
@testable import Nasby

/// With iOS's Button Shapes on, a row and a menu keep to their room: no capsule behind the words, and nothing over the name above.
@MainActor
final class ButtonShapesTests: XCTestCase {
    private struct Page: View {
        var body: some View {
            CardForm {
                Section {
                    Button("Add a folder") {}
                    Button("Delete account", role: .destructive) {}
                    VStack(alignment: .leading, spacing: 5) {
                        Text("Look").font(.footnote)
                        ChoiceMenu(name: "Look", now: "Black and white") { Button("Color") {} }
                    }
                }
            }
            .tint(.blue)
        }
    }

    /// What a row looks like: how high it is, how much of it is the card's own color, and where the last mark on it stands.
    private struct Seen {
        var height: CGFloat
        var bare: Double
        var right: Int
        var red: Bool
    }

    private func look(shapes: Bool) async throws -> [Seen] {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 402, height: 640)
        window.overrideUserInterfaceStyle = .dark
        window.rootViewController = UIHostingController(rootView: Page().environment(\._accessibilityShowButtonShapes, shapes))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func cells(_ view: UIView) -> [UICollectionViewCell] { (view as? UICollectionViewCell).map { [$0] } ?? view.subviews.flatMap(cells) }
        try await Task.sleep(for: .seconds(1))
        let rows = cells(window).sorted { $0.frame.minY < $1.frame.minY }
        XCTAssertEqual(rows.count, 3)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.preferredRange = .standard
        let image = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        let picture = try XCTUnwrap(image.cgImage), data = try XCTUnwrap(picture.dataProvider?.data as Data?)
        return rows.map { row in
            // Inside the card's margins and away from the separators
            let frame = row.convert(row.bounds, to: window).insetBy(dx: 12, dy: 3).integral
            func color(_ x: Int, _ y: Int) -> [Int] { data[(y * picture.bytesPerRow + x * 4)..<(y * picture.bytesPerRow + x * 4 + 3)].map(Int.init) }
            let ground = color(Int(frame.minX), Int(frame.minY))
            var bare = 0, all = 0, right = 0, red = false
            for y in Int(frame.minY)..<Int(frame.maxY) {
                for x in Int(frame.minX)..<Int(frame.maxX) {
                    let here = color(x, y)
                    all += 1
                    if zip(here, ground).allSatisfy({ abs($0 - $1) < 4 }) { bare += 1 } else { right = max(right, x) }
                    // Whichever way round the bytes are, red has one high end and two low
                    if max(here[0], here[2]) > 180, here[1] < 110, min(here[0], here[2]) < 110 { red = true }
                }
            }
            return Seen(height: row.bounds.height, bare: Double(bare) / Double(all), right: right, red: red)
        }
    }

    func testRowsAndMenusKeepToTheirRoom() async throws {
        let off = try await look(shapes: false), on = try await look(shapes: true)
        for row in 0..<2 {
            XCTAssertEqual(on[row].height, off[row].height, accuracy: 1, "row \(row) is as high")
            XCTAssertEqual(on[row].right, off[row].right, accuracy: 4, "nothing behind the words of row \(row) reaches past them")
            XCTAssertGreaterThan(on[row].bare, off[row].bare - 0.05, "no capsule in row \(row)")
        }
        XCTAssertTrue(off[1].red)
        XCTAssertTrue(on[1].red, "a destructive row stays red")
        // The menu's box has its own room, under the name
        XCTAssertGreaterThanOrEqual(on[2].height, off[2].height + 12, "the menu's row makes room for its box")
    }

    /// A menu on a page, beside other things: a chip and a few words take the room they have otherwise, and nothing is drawn round them.
    func testAMenuOnAPageGetsNoCapsule() async throws {
        func size(shapes: Bool, isWords: Bool) -> CGSize {
            UIHostingController(rootView: Menu { Button("Any time") {} } label: { Text("At night").padding(.vertical, 12) }
                .ownShape(isWords: isWords).environment(\._accessibilityShowButtonShapes, shapes))
                .sizeThatFits(in: CGSize(width: 400, height: 200))
        }
        for isWords in [false, true] {
            let off = size(shapes: false, isWords: isWords), on = size(shapes: true, isWords: isWords)
            XCTAssertEqual(on.width, off.width, accuracy: 1, "words: \(isWords)")
            XCTAssertEqual(on.height, off.height, accuracy: 1, "words: \(isWords)")
        }
    }

    /// A button that's a row reacts beyond its words, and takes no more room for it.
    func testAWholeRowTakesTheRoomOfItsWords() {
        func size(_ row: some View) -> CGSize { UIHostingController(rootView: row).sizeThatFits(in: CGSize(width: 400, height: 200)) }
        let plain = size(Button("Sign out", role: .destructive) {}), whole = size(Button("Sign out", role: .destructive) {}.wholeRow())
        XCTAssertEqual(whole.width, plain.width, accuracy: 1)
        XCTAssertEqual(whole.height, plain.height, accuracy: 1)
    }

    func testAWordInTheBarGetsRoomRoundIt() {
        func width(shapes: Bool) -> CGFloat {
            UIHostingController(rootView: BarWord("Save").environment(\._accessibilityShowButtonShapes, shapes))
                .sizeThatFits(in: CGSize(width: 400, height: 100)).width
        }
        XCTAssertEqual(width(shapes: true), width(shapes: false) + 24, accuracy: 1)
    }
}
