import SwiftUI
import XCTest
@testable import Nasby

/// What a page hangs on the rows of its list is still there in the list on the screen, in one column or two, and an iPhone that's
/// turned keeps the rows it has.
@MainActor
final class ListRowsTests: XCTestCase {
    @Observable final class Kept {
        var names = ["One", "Two", "Three"]
        var text = ""
        var editing = EditMode.inactive
    }

    private struct Page: View {
        @Bindable var kept: Kept

        var body: some View {
            CardForm {
                Section("Folders") {
                    ForEach(kept.names, id: \.self) { Text($0) }.onDelete { kept.names.remove(atOffsets: $0) }
                    Button("Add a folder") {}
                }
                Section { TextField("Name", text: $kept.text) }
                Section { Button("Save") {}.filledRow(enabled: true) }
            }
            .environment(\.editMode, $kept.editing)
        }
    }

    /// The page on a window this wide, and the lists in it, once they stay as they are.
    private func open(_ kept: Kept, width: CGFloat, isTight: Bool, _ look: (UIWindow, @MainActor () -> [UICollectionViewCell]) async throws -> Void) async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let space = Space.shared, before = (space.isTight, space.width)
        (space.isTight, space.width) = (isTight, width)
        defer { (space.isTight, space.width) = before }
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: width, height: 640)
        window.rootViewController = UIHostingController(rootView: Page(kept: kept))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func lists(_ view: UIView) -> [UICollectionView] { (view as? UICollectionView).map { [$0] } ?? view.subviews.flatMap(lists) }
        func rows() -> [UICollectionViewCell] {
            lists(window).sorted { $0.convert($0.bounds, to: window).minX < $1.convert($1.bounds, to: window).minX }
                .flatMap { $0.visibleCells.sorted { $0.frame.minY < $1.frame.minY } }
        }
        var last = 0
        for _ in 0..<60 {
            try await Task.sleep(for: .milliseconds(200))
            if rows().count == 6, last == 6 { break }
            last = rows().count
        }
        try await look(window, rows)
    }

    private func color(at point: CGPoint, in window: UIWindow) -> [CGFloat] {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.preferredRange = .standard
        let spot = UIGraphicsImageRenderer(bounds: CGRect(x: point.x.rounded(), y: point.y.rounded(), width: 1, height: 1), format: format).image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        guard let data = spot.cgImage?.dataProvider?.data as Data?, data.count >= 4 else { return [] }
        return data.prefix(4).map { CGFloat($0) / 255 }
    }

    /// The color of a row's own ground near its lower left corner, where no words stand.
    private func ground(_ row: UICollectionViewCell, in window: UIWindow) -> [CGFloat] {
        let frame = row.convert(row.bounds, to: window)
        return color(at: CGPoint(x: frame.minX + 30, y: frame.maxY - 6), in: window)
    }

    /// Folders that can't be taken off a list, and a button in dark words on a dark card, are what comes of it otherwise.
    func testARowKeepsWhatThePageHungOnIt() async throws {
        for (width, isTight) in [(402.0, false), (466, true), (951, true)] {
            let kept = Kept()
            try await open(kept, width: width, isTight: isTight) { window, rows in
                XCTAssertEqual(rows().count, 6)
                let grounds = rows().map { self.ground($0, in: window) }
                XCTAssertEqual(Set(grounds.dropLast()).count, 1, "a card is a card, \(width) wide")
                XCTAssertNotEqual(grounds.last, grounds.first, "the button fills its row, \(width) wide")
                kept.editing = .active
                try await Task.sleep(for: .milliseconds(900))
                let goes = rows().map { ($0 as? UICollectionViewListCell)?.accessories.contains { "\($0.accessoryType)" == "delete" } == true }
                XCTAssertEqual(goes, [true, true, true, false, false, false], "only the folders can be taken away, \(width) wide")
            }
        }
    }

    /// From where to where a row's card is seen, a little above the row's lower edge.
    private func seen(_ row: UICollectionViewCell, in window: UIWindow) -> ClosedRange<CGFloat>? {
        let frame = row.convert(row.bounds, to: window), format = UIGraphicsImageRendererFormat()
        format.scale = 2
        format.preferredRange = .standard
        let line = UIGraphicsImageRenderer(bounds: CGRect(x: 0, y: (frame.maxY - 6).rounded(), width: window.bounds.width, height: 1), format: format).image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        guard let image = line.cgImage, let data = image.dataProvider?.data as Data? else { return nil }
        let step = image.bitsPerPixel / 8, inside = Int(2 * (frame.minX + 30))
        func isCard(_ x: Int) -> Bool { (0..<3).allSatisfy { abs(Int(data[x * step + $0]) - Int(data[inside * step + $0])) < 4 } }
        guard inside < image.width else { return nil }
        let first = (0..<inside).reversed().first { !isCard($0) } ?? -1, last = (inside..<image.width).first { !isCard($0) } ?? image.width
        return CGFloat(first + 1) / 2...CGFloat(last) / 2
    }

    /// Lists beside each other meet in less room than their margins take. Each card is seen as far as its rows go all the same,
    /// and all of them are as wide.
    func testACardIsWholeWhereTwoListsMeet() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let space = Space.shared, before = (space.isTight, space.width)
        defer { (space.isTight, space.width) = before }
        func rows(_ name: String) -> some View { Section { ForEach(0..<5) { Text("\(name) \($0)") } } }
        let pages: [(CGFloat, Int, AnyView)] = [
            (951, 2, AnyView(CardList { rows("One"); rows("Two") })),
            (951, 2, AnyView(CardPair { rows("Mine") } others: { rows("More") } last: {})),
            (1040, 3, AnyView(CardList(most: 3) { rows("One"); rows("Two"); rows("Three") }))
        ]
        for isTight in [true, false] {
            for (n, (width, count, page)) in pages.enumerated() {
                (space.isTight, space.width) = (isTight, width)
                let window = UIWindow(windowScene: scene)
                window.frame = CGRect(x: 0, y: 0, width: width, height: 640)
                window.rootViewController = UIHostingController(rootView: page)
                window.makeKeyAndVisible()
                defer { window.isHidden = true; window.rootViewController = nil }
                func lists(_ view: UIView) -> [UICollectionView] { (view as? UICollectionView).map { [$0] } ?? view.subviews.flatMap(lists) }
                /// The second row of each, which has no corners.
                func seconds() -> [UICollectionViewCell] { lists(window).compactMap { $0.cellForItem(at: IndexPath(item: 1, section: 0)) } }
                for _ in 0..<60 where seconds().count != count { try await Task.sleep(for: .milliseconds(100)) }
                try await Task.sleep(for: .milliseconds(400))
                let widths = seconds().map(\.frame.width)
                XCTAssertEqual(widths.count, count)
                XCTAssertEqual(try XCTUnwrap(widths.max()), try XCTUnwrap(widths.min()), accuracy: 0.6, "page \(n), tight: \(isTight)")
                for row in seconds() {
                    let its = row.convert(row.bounds, to: window), seen = try XCTUnwrap(seen(row, in: window))
                    XCTAssertEqual(seen.lowerBound, its.minX, accuracy: 0.6, "page \(n), tight: \(isTight)")
                    XCTAssertEqual(seen.upperBound, its.maxX, accuracy: 0.6, "page \(n), tight: \(isTight)")
                }
            }
        }
    }

    @Observable final class Asking {
        var isOpen = false
        var name = ""
    }

    /// Its last card, which asks something and has a field, stands in the second list where there are two.
    private struct AskingPage: View {
        @Bindable var asking: Asking

        var body: some View {
            CardForm {
                Section("One") { ForEach(0..<5) { Text("Row \($0)") } }
                Section("Two") { ForEach(0..<2) { Text("Row \($0)") } }
                Section("Three") {
                    Button("Choose") { asking.isOpen = true }.sheet(isPresented: $asking.isOpen) { Text("Folders") }
                    TextField("Name", text: $asking.name)
                }
            }
        }
    }

    /// An iPhone Duo is folded with something open over a page, or in the middle of a word. The page waits with its lists: the
    /// row that asked, or is typed in, would go to another one, and what's open would close.
    func testFoldingClosesNothing() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let space = Space.shared, before = (space.isTight, space.width)
        (space.isTight, space.width) = (true, 951)
        defer { (space.isTight, space.width) = before }
        let window = UIWindow(windowScene: scene), asking = Asking()
        window.frame = CGRect(x: 0, y: 0, width: 951, height: 640)
        window.rootViewController = UIHostingController(rootView: AskingPage(asking: asking))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func lists(_ view: UIView) -> Int { view is UICollectionView ? 1 : view.subviews.map(lists).reduce(0, +) }
        func field(_ view: UIView) -> UITextField? { view as? UITextField ?? view.subviews.lazy.compactMap(field).first }
        func until(_ holds: () -> Bool) async throws { for _ in 0..<60 where !holds() { try await Task.sleep(for: .milliseconds(100)) } }
        func fold(_ width: CGFloat) async throws {
            window.frame.size.width = width
            try await Task.sleep(for: .milliseconds(900))
        }
        try await until { lists(window) == 2 && field(window) != nil }
        XCTAssertEqual(lists(window), 2)

        asking.isOpen = true
        try await until { window.rootViewController?.presentedViewController != nil }
        let sheet = try XCTUnwrap(window.rootViewController?.presentedViewController)
        for width: CGFloat in [466, 951, 466] {
            try await fold(width)
            XCTAssertTrue(window.rootViewController?.presentedViewController === sheet, "it closed at a width of \(width)")
        }
        asking.isOpen = false
        try await until { window.rootViewController?.presentedViewController == nil && lists(window) == 1 }
        XCTAssertEqual(lists(window), 1, "with that gone, it's laid out for the room it has")
        XCTAssertNil(window.rootViewController?.presentedViewController)

        try await until { field(window) != nil }
        let typed = try XCTUnwrap(field(window))
        XCTAssertTrue(typed.becomeFirstResponder())
        try await Task.sleep(for: .milliseconds(500))
        for width: CGFloat in [951, 466, 951] {
            try await fold(width)
            XCTAssertTrue(typed.isFirstResponder && field(window) === typed, "nobody types any more at a width of \(width)")
        }
        typed.resignFirstResponder()
        try await until { lists(window) == 2 }
        XCTAssertEqual(lists(window), 2)
    }

    @MainActor @Observable final class Looking {
        var words = ""
        var found = 0
        @ObservationIgnored var places: [Int: CGFloat] = [:]
    }

    /// A page with a field, and with rows as soon as something is found.
    private struct LookingPage: View {
        struct Thing: Identifiable { var id: Int }
        @Bindable var looking: Looking

        var body: some View {
            Upkeep.Scroll {
                TextField("Look for…", text: $looking.words)
                if looking.found > 0 {
                    // Three beside each other also where the iPhone is folded, whose camera takes some of the window's width
                    Upkeep.Rows(items: (0..<looking.found).map(Thing.init), least: 250) { thing in
                        Text("Thing \(thing.id)").frame(maxWidth: .infinity, minHeight: 56)
                            .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).minX } action: { looking.places[thing.id] = $0 }
                    }
                }
            }
        }
    }

    /// Rows that come while somebody types stand beside each other at once. They don't wait: there were none that could be lost.
    func testWhatIsFoundWhileSomebodyTypesStandsInColumns() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), looking = Looking()
        window.frame = CGRect(x: 0, y: 0, width: 951, height: 640)
        window.rootViewController = UIHostingController(rootView: LookingPage(looking: looking))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func field(_ view: UIView) -> UITextField? { view as? UITextField ?? view.subviews.lazy.compactMap(field).first }
        func until(_ holds: () -> Bool) async throws { for _ in 0..<60 where !holds() { try await Task.sleep(for: .milliseconds(100)) } }
        try await until { field(window) != nil }
        let typed = try XCTUnwrap(field(window))
        XCTAssertTrue(typed.becomeFirstResponder())
        looking.found = 9
        try await until { looking.places.count == 9 }
        try await Task.sleep(for: .milliseconds(700))
        XCTAssertEqual(Set(looking.places.values.map { $0.rounded() }).count, 3)
        XCTAssertTrue(typed.isFirstResponder)
    }

    @MainActor @Observable final class Question { var row: Int?; var goes: Int? }

    /// Rows that stand beside each other and are made as they come into sight, as in the Trash, each with a question of its own.
    private struct RowsPage: View {
        struct Thing: Identifiable { var id: Int }
        @Bindable var question: Question

        var body: some View {
            ScrollViewReader { page in
                Upkeep.Scroll {
                    Upkeep.Rows(items: (0..<60).map(Thing.init), least: 280) { thing in
                        Text("Thing \(thing.id)").frame(maxWidth: .infinity, minHeight: 56)
                            .confirmationDialog("Delete it?", isPresented: Binding { question.row == thing.id } set: { if !$0 { question.row = nil } },
                                                titleVisibility: .visible) { Button("Delete", role: .destructive) {} }
                    }
                }
                .onChange(of: question.goes) { if let goes = question.goes { page.scrollTo(goes, anchor: .center) } }
            }
        }
    }

    /// Three stand beside each other on an iPhone Duo that's open and one on a folded one, so most rows are far out of sight there
    /// all at once: a row that's gone took its question along. Which of them was asked about stayed noted, and the question came
    /// up by itself when that row was scrolled to.
    func testFoldingLeavesTheQuestionAboutARowOpen() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), question = Question()
        window.frame = CGRect(x: 0, y: 0, width: 951, height: 640)
        window.rootViewController = UIHostingController(rootView: RowsPage(question: question))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func until(_ holds: () -> Bool) async throws { for _ in 0..<60 where !holds() { try await Task.sleep(for: .milliseconds(100)) } }
        try await Task.sleep(for: .milliseconds(700))
        question.goes = 40
        try await Task.sleep(for: .milliseconds(700))
        question.row = 40
        try await until { window.rootViewController?.presentedViewController != nil }
        let asked = try XCTUnwrap(window.rootViewController?.presentedViewController)
        for width: CGFloat in [466, 951, 466] {
            window.frame.size.width = width
            try await Task.sleep(for: .milliseconds(900))
            XCTAssertTrue(window.rootViewController?.presentedViewController === asked, "it closed at a width of \(width)")
        }
    }

    @MainActor @Observable final class Files { var names = (0..<9).map { "File \($0)" } }

    private struct FilesPage: View {
        var files: Files

        var body: some View {
            CardList {
                Section { Text("\(files.names.count) files") }
                Section("Files") { ForEach(files.names, id: \.self) { Text($0) } }
            }
        }
    }

    /// Nine files stand in two columns, as they're all the page has. With two of them removed there are too few for that on a page
    /// that's just opened, and on this one those that are left stay on their side.
    func testFilesStayOnTheirSideAsOthersGo() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let space = Space.shared, before = (space.isTight, space.width)
        (space.isTight, space.width) = (true, 951)
        defer { (space.isTight, space.width) = before }
        func lists(_ view: UIView) -> [UICollectionView] { (view as? UICollectionView).map { [$0] } ?? view.subviews.flatMap(lists) }
        func rows(_ files: Files, removing gone: [String]) async throws -> [Int] {
            let window = UIWindow(windowScene: scene)
            window.frame = CGRect(x: 0, y: 0, width: 951, height: 640)
            window.rootViewController = UIHostingController(rootView: FilesPage(files: files))
            window.makeKeyAndVisible()
            defer { window.isHidden = true; window.rootViewController = nil }
            func counts() -> [Int] { lists(window).sorted { $0.convert($0.bounds, to: window).minX < $1.convert($1.bounds, to: window).minX }.map(\.visibleCells.count) }
            for _ in 0..<60 where counts().reduce(0, +) < files.names.count + 1 { try await Task.sleep(for: .milliseconds(100)) }
            for name in gone {
                files.names.removeAll { $0 == name }
                try await Task.sleep(for: .milliseconds(700))
            }
            return counts()
        }
        let nine = try await rows(Files(), removing: []), seven = try await rows(Files(), removing: ["File 0", "File 1"])
        XCTAssertEqual(nine.reduce(0, +), 10)
        XCTAssertGreaterThan(nine[1], 2)
        XCTAssertEqual(seven, [nine[0] - 2, nine[1]], "both went from the first column")
        let few = Files()
        few.names.removeFirst(2)
        let opened = try await rows(few, removing: [])
        XCTAssertEqual(opened, [1, 7], "opened with seven, it's a card beside another")
    }

    private struct Heights: View {
        var asked: Bool

        var body: some View {
            List {
                Section("Name") {
                    if asked, #available(iOS 26.0, *) { rows.listRowInsets([], 7) } else { rows }
                }
            }
        }

        @ViewBuilder private var rows: some View {
            Text("One")
            Toggle("Two", isOn: .constant(true))
            VStack(alignment: .leading) { Text("Three"); Text("with a line under it").font(.footnote) }
            TextField("Four", text: .constant(""))
        }
    }

    /// Where rows aren't to be closer together, they're asked for no edge at all. That has to leave them as iOS has them.
    func testAskedForNoEdgeRowsStayAsTheyAre() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        func heights(asked: Bool) async throws -> [CGFloat] {
            let window = UIWindow(windowScene: scene)
            window.frame = CGRect(x: 0, y: 0, width: 402, height: 640)
            window.rootViewController = UIHostingController(rootView: Heights(asked: asked))
            window.makeKeyAndVisible()
            defer { window.isHidden = true; window.rootViewController = nil }
            func list(_ view: UIView) -> UICollectionView? { view as? UICollectionView ?? view.subviews.lazy.compactMap(list).first }
            for _ in 0..<40 where (list(window)?.visibleCells.count ?? 0) < 4 { try await Task.sleep(for: .milliseconds(100)) }
            try await Task.sleep(for: .milliseconds(300))
            return (list(window)?.visibleCells ?? []).map(\.frame).sorted { $0.minY < $1.minY }.map(\.height)
        }
        let usual = try await heights(asked: false), now = try await heights(asked: true)
        XCTAssertEqual(usual.count, 4)
        XCTAssertEqual(now, usual)
    }

    /// An ordinary iPhone that's turned has its rows closer together, and they're the same rows: made anew, the one that's
    /// typed in lost the keyboard.
    func testTurningAnIPhoneKeepsTheKeyboard() async throws {
        func field(_ view: UIView) -> UITextField? { view as? UITextField ?? view.subviews.lazy.compactMap(field).first }
        try await open(Kept(), width: 402, isTight: false) { window, _ in
            let first = try XCTUnwrap(field(window))
            XCTAssertTrue(first.becomeFirstResponder())
            for isTight in [true, false] {
                Space.shared.isTight = isTight
                try await Task.sleep(for: .milliseconds(700))
                XCTAssertTrue(field(window) === first, "another field, \(isTight ? "on its side" : "upright")")
                XCTAssertTrue(first.isFirstResponder)
            }
        }
    }
}
