import SwiftUI
import XCTest
@testable import Nasby

/// How pages use a wide screen: lists in columns, cards and rows beside each other, one line at the top.
@MainActor
final class SpaceTests: XCTestCase {
    private func shape(_ id: String, _ rows: Int, header: Bool = false, footer: Bool = false) -> ListColumns.Shape {
        ListColumns.Shape(id: id, rows: rows, hasHeader: header, hasFooter: footer)
    }

    /// Its rows have names, as they do on a page.
    private func named(_ id: String, _ rows: Int) -> ListColumns.Shape {
        ListColumns.Shape(id: id, rows: rows, names: (0..<rows).map { AnyHashable("\(id) \($0)") })
    }

    private func start(_ id: String, _ row: Int = 0, _ name: String? = nil) -> ListColumns.Start {
        ListColumns.Start(section: id, row: row, name: name.map { AnyHashable($0) })
    }

    // ---------------------------------------------------------------- lists

    func testHowManyListsStandBesideEachOther() {
        func count(_ width: CGFloat) -> Int { ListColumns.count(in: width, least: ListColumns.least) }
        XCTAssertEqual([375, 440, 466].map(count), [1, 1, 1], "upright")
        XCTAssertEqual([678, 669, 874].map(count), [2, 2, 2])
        XCTAssertEqual([581, 586, 650].map(count), [2, 2, 2], "a sheet on an iPhone Duo: folded on its side, and open")
        XCTAssertEqual(count(951), 3, "an open iPhone Duo on its side, for a page that has use for three")
        XCTAssertEqual(ListColumns.count(in: 678, least: ListColumns.least * 1.5), 1, "large type")
    }

    func testTheColumnsAreAboutAsLong() {
        let five = [shape("a", 3), shape("b", 4), shape("c", 2), shape("d", 1), shape("e", 6)]
        XCTAssertEqual(ListColumns.starts(five, columns: 1), [])
        XCTAssertEqual(ListColumns.starts(five, columns: 2), [start("d")], "9 and 7: the longer one first")
        XCTAssertEqual(ListColumns.starts(five, columns: 3), [start("c"), start("e")])         // 7, 3 and 6
        XCTAssertEqual(ListColumns.starts([shape("a", 5)], columns: 2), [], "one section isn't taken apart unasked")
        XCTAssertEqual(ListColumns.starts([shape("a", 1), shape("b", 1)], columns: 3), [start("b")], "no more columns than sections")
        XCTAssertEqual(ListColumns.starts([], columns: 3), [])
    }

    func testALongSectionGoesOnInTheNextColumn() {
        XCTAssertEqual(ListColumns.starts([shape("a", 5)], columns: 2, flows: true), [start("a", 3)], "the longer half first")
        XCTAssertEqual(ListColumns.starts([shape("a", 2)], columns: 2, flows: true), [start("a", 1)])
        XCTAssertEqual(ListColumns.starts([shape("a", 1)], columns: 2, flows: true), [])
        // Among others, one row doesn't stand apart from the rest of its section
        let menu = [shape("top", 4), shape("files", 8, header: true), shape("media", 4, header: true), shape("system", 7, header: true)]
        for start in ListColumns.starts(menu, columns: 3, flows: true) where start.row > 0 {
            let rows = menu.first { $0.id == start.section }!.rows
            XCTAssertGreaterThan(start.row, 1)
            XCTAssertGreaterThan(rows - start.row, 1)
        }
    }

    /// Every row is in one column, once, and in its order.
    func testNoRowIsLost() {
        for flows in [false, true] {
            for columns in 1...3 {
                for sections in [[shape("a", 1)], [shape("a", 7)], [shape("a", 3, header: true), shape("b", 0), shape("c", 11, footer: true), shape("d", 2)]] {
                    let parts = ListColumns.parts(sections, from: ListColumns.starts(sections, columns: columns, flows: flows))
                    XCTAssertLessThanOrEqual(parts.count, columns)
                    XCTAssertFalse(parts.contains { $0.isEmpty })
                    let rows = parts.joined().flatMap { part in (part.rows ?? 0..<sections[part.at].rows).map { "\(part.at)-\($0)" } }
                    XCTAssertEqual(rows, sections.enumerated().flatMap { at, one in (0..<one.rows).map { "\(at)-\($0)" } })
                }
            }
        }
    }

    /// A section that comes or goes doesn't throw what stays from one side to the other.
    func testWhatStandsInAColumnStaysThere() {
        let before = [shape("a", 3), shape("b", 3), shape("c", 3), shape("d", 3)], starts = ListColumns.starts(before, columns: 2)
        XCTAssertEqual(starts, [start("c")])
        let grown = [shape("a", 3), shape("b", 3), shape("c", 3), shape("d", 6)]
        XCTAssertEqual(ListColumns.starts(grown, columns: 2, kept: starts), starts)
        XCTAssertEqual(ListColumns.starts(grown, columns: 2), [start("d")], "made anew, it would begin elsewhere")
        let long = [shape("a", 3), shape("b", 3), shape("c", 20), shape("d", 20)]
        XCTAssertNotEqual(ListColumns.starts(long, columns: 2, kept: starts), starts, "too long to stay")
        XCTAssertEqual(ListColumns.starts([shape("a", 3), shape("d", 3)], columns: 2, kept: starts), [start("d")], "what it began with has gone")
        XCTAssertEqual(ListColumns.starts(before, columns: 1, kept: starts), [], "folded, there's one")
    }

    /// A row that's put back takes itself out of its column, and no other goes across for it.
    func testARowThatGoesLeavesTheOthersWhereTheyAre() {
        func list(_ names: [String]) -> [ListColumns.Shape] { [ListColumns.Shape(id: "a", rows: names.count, names: names)] }
        let names = (0..<12).map { "file\($0)" }, starts = ListColumns.starts(list(names), columns: 2, flows: true)
        XCTAssertEqual(starts.first?.name, "file6")
        let less = ListColumns.starts(list(names.filter { $0 != "file2" }), columns: 2, flows: true, kept: starts)
        XCTAssertEqual(less, [start("a", 5, "file6")])
        XCTAssertEqual(ListColumns.starts(list(names.filter { $0 != "file6" }), columns: 2, flows: true, kept: starts), [start("a", 6, "file7")])
        let few = ["file0", "file1"] + names.suffix(6)
        XCTAssertEqual(ListColumns.starts(list(few), columns: 2, flows: true, kept: starts), [start("a", 2, "file6")], "6 rows beside 2")
        let many = (0..<20).map { "file\($0)" }, half = ListColumns.starts(list(many), columns: 2, flows: true)
        XCTAssertEqual(half.first?.name, "file10")
        let last = ["file0", "file1"] + many.suffix(10)
        XCTAssertEqual(ListColumns.starts(list(last), columns: 2, flows: true, kept: half), [start("a", 6, "file14")], "2 beside 10 is too uneven")
        XCTAssertEqual(ListColumns.starts(list(Array(many.suffix(10))), columns: 2, flows: true, kept: half), [start("a", 5, "file15")], "none left above it")
    }

    /// The heading that was tapped stays under the finger: in its column, with the same above it.
    func testAGroupIsFoldedWhereItStands() {
        let menu = [shape("top", 5), shape("files", 8, header: true), shape("media", 4, header: true), shape("addons", 14, header: true),
                    shape("system", 7, header: true), shape("saved", 1, header: true), shape("settings", 1)]
        func above(_ id: String, _ sections: [ListColumns.Shape], _ starts: [ListColumns.Start]) -> [String] {
            let columns = ListColumns.parts(sections, from: starts)
            for (n, column) in columns.enumerated() {
                if let at = column.firstIndex(where: { $0.id == AnyHashable(id) && ($0.rows?.lowerBound ?? 0) == 0 }) {
                    return ["\(n)"] + column[..<at].map { "\($0.id) \($0.rows ?? 0..<sections[$0.at].rows)" }
                }
            }
            return []
        }
        for columns in 2...3 {
            let open = ListColumns.starts(menu, columns: columns, flows: true)
            XCTAssertEqual(open.count, columns - 1)
            for group in ["files", "media", "addons", "system"] {
                let folded = menu.map { $0.id == AnyHashable(group) ? shape(group, 0, header: true) : $0 }
                let now = ListColumns.starts(folded, columns: columns, flows: true, kept: open)
                XCTAssertEqual(above(group, folded, now), above(group, menu, open), "\(group) folded in \(columns)")
                let again = ListColumns.starts(menu, columns: columns, flows: true, kept: now)
                XCTAssertEqual(above(group, menu, again), above(group, menu, open), "\(group) opened again in \(columns)")
            }
        }
    }

    /// A number before a list, or the way to one more after it, doesn't keep all of the list to one half of the screen.
    func testAListWithARowBesideItStandsInBothColumns() {
        XCTAssertTrue(ListColumns.isOneList([shape("a", 2)]))
        XCTAssertTrue(ListColumns.isOneList([shape("kept", 1), shape("files", 20)]))
        XCTAssertTrue(ListColumns.isOneList([shape("links", 11), shape("ended", 1)]), "as it was before one of them ended")
        XCTAssertFalse(ListColumns.isOneList([shape("a", 1), shape("b", 4)]), "two small cards")
        XCTAssertFalse(ListColumns.isOneList([shape("a", 9), shape("b", 8), shape("c", 9)]), "a page of cards")
        XCTAssertFalse(ListColumns.isOneList([shape("a", 1), shape("b", 32)]), "too many to read down and then down again")
        XCTAssertEqual(ListColumns.starts([shape("kept", 1), shape("files", 20)], columns: 2, flows: true), [start("files", 10)])
    }

    /// One more or one less doesn't put a list that's on the screen in columns, or take it out of them.
    func testAListStaysAsItWasPutInTheColumns() {
        func list(_ rows: Int) -> [ListColumns.Shape] { [named("kept", 1), named("files", rows)] }
        func divides(_ rows: Int, was isDivided: Bool, _ before: Int) -> Bool {
            ListColumns.divides(list(rows), stood: .init(isDivided: isDivided, list(before)))
        }
        XCTAssertTrue(ListColumns.divides(list(8), stood: nil))
        XCTAssertFalse(ListColumns.divides(list(7), stood: nil))
        XCTAssertTrue(divides(7, was: true, 8))
        XCTAssertFalse(divides(12, was: false, 5), "the rest of a list that began with five")
        XCTAssertTrue(divides(12, was: false, 1), "only now there's a list")
        XCTAssertTrue(divides(40, was: true, 31))
        XCTAssertFalse(divides(200, was: true, 31), "that one would be read to the end before the next is begun")
        let cards = [named("a", 9), named("b", 8), named("c", 9)]
        XCTAssertFalse(ListColumns.divides(cards, stood: .init(isDivided: true, [named("a", 1)])), "what was one row until now is a page of cards")
    }

    /// What a search finds takes the place of a page's cards, or of what the letter before it found: it's another list.
    func testAnotherListIsPutInTheColumnsAnew() {
        let pages = [named("files", 4), named("access", 3), named("system", 2), named("more", 1)], hits = [named("hits", 25)]
        XCTAssertTrue(ListColumns.divides(hits, stood: .init(isDivided: false, pages)))
        XCTAssertFalse(ListColumns.divides(pages, stood: .init(isDivided: true, hits)))
        // Too many to be named, and then the few that are left of them
        XCTAssertTrue(ListColumns.divides([named("hits", 12)], stood: .init(isDivided: false, [shape("hits", 100)])))
        XCTAssertTrue(ListColumns.divides([named("hits", 5)], stood: .init(isDivided: true, [named("hits", 12)])), "five of those twelve")
    }

    // ---------------------------------------------------------------- cards

    private func frames(_ spans: [Int], _ heights: [CGFloat], in width: CGFloat, most: Int = .max) -> [CGRect] {
        CardColumns.frames(spans, lanes: CardColumns.lanes(in: width, least: 290, spacing: 10, most: most), spacing: 10) { card, _ in heights[card] }
    }

    func testCardsStandBesideEachOther() {
        XCTAssertEqual(frames([1, 1, 1], [100, 100, 100], in: 900).map(\.minY), [0, 0, 0])
        XCTAssertEqual(frames([1, 1, 1], [100, 100, 100], in: 600).map(\.minY), [0, 0, 110])
        // Two cards on a page for three have half of it each
        XCTAssertEqual(frames([1, 1], [100, 100], in: 910, most: 2).map(\.width), [450, 450])
        XCTAssertEqual(CardColumns.lanes(in: 330, least: 290, spacing: 10).count, 1)
    }

    func testACardOverTwoColumnsHasAnotherBesideIt() {
        let wide = frames([2, 1, 1], [200, 90, 90], in: 920)
        XCTAssertEqual(wide[0], CGRect(x: 0, y: 0, width: 610, height: 200))
        XCTAssertEqual(wide[1].minX, 620)
        XCTAssertEqual(wide[1].minY, 0)
        XCTAssertEqual(wide[2].minY, 100, "under the short one, not under the tall one")
        XCTAssertEqual(frames([2, 1], [200, 90], in: 330).map(\.width), [330, 330], "one column has no two")
    }

    /// A card for the whole width runs beside a tall picture when it would else begin under it.
    func testNothingWaitsUnderATallPicture() {
        let page = frames([1, 1, 1, .max], [500, 160, 150, 200], in: 900)
        XCTAssertEqual(page[3].minY, 170)
        XCTAssertEqual(page[3].minX, page[1].minX)
        XCTAssertEqual(page[3].maxX, 900, accuracy: 0.1)
        // Under cards of about the same height it has all of it
        XCTAssertEqual(frames([1, 1, 1, .max], [200, 160, 150, 200], in: 900)[3], CGRect(x: 0, y: 210, width: 900, height: 200))
    }

    func testCardsNeverLieOverEachOther() {
        for width in [330, 460, 640, 678, 951] as [CGFloat] {
            let all = frames([1, .max, 1, 2, 1, 1, 2, .max, 1], [120, 60, 300, 90, 40, 500, 70, 30, 80], in: width)
            for (n, one) in all.enumerated() {
                XCTAssertGreaterThanOrEqual(one.minX, 0)
                XCTAssertLessThanOrEqual(one.maxX, width + 0.1)
                for other in all.dropFirst(n + 1) { XCTAssertFalse(one.insetBy(dx: 0.1, dy: 0.1).intersects(other), "\(width): \(one) and \(other)") }
            }
        }
    }

    func testRowsBesideEachOther() {
        func across(_ rows: Int, _ width: CGFloat, _ least: CGFloat = 300) -> Int { Upkeep.Rows<DueEntry, EmptyView>.across(rows, in: width, least: least) }
        XCTAssertEqual(across(20, 370), 1)
        XCTAssertEqual(across(20, 927), 3)
        XCTAssertEqual(across(2, 927), 2, "two have half each")
        XCTAssertEqual(across(20, 927, 400), 2)
        XCTAssertEqual(across(0, 927), 1)
        XCTAssertEqual(across(5, 0), 1, "before it's measured")
    }

    func testTwoPartsOfAPage() {
        typealias Parts = TwoParts<EmptyView, EmptyView>
        XCTAssertTrue(Parts.isBeside(927, isAcross: true, isLarge: false))
        XCTAssertTrue(Parts.isBeside(654, isAcross: true, isLarge: false), "a folded iPhone Duo on its side")
        XCTAssertFalse(Parts.isBeside(645, isAcross: false, isLarge: false), "open and upright it's higher than wide")
        XCTAssertFalse(Parts.isBeside(361, isAcross: false, isLarge: false))
        XCTAssertFalse(Parts.isBeside(927, isAcross: true, isLarge: true), "large type needs the width")
    }

    func testAShelfIsAsWideAsItsCoversNeed() {
        XCTAssertEqual([0, 1, 2, 3, 5, 6, 40].map(LibraryView.columns), [1, 1, 1, 2, 2, .max, .max])
    }

    // ---------------------------------------------------------------- one line at the top

    /// A film's or an album's name stands in the bar where all of it fits there. Elsewhere the page opens with it.
    func testANameFitsInTheBar() {
        let space = Space.shared, before = (space.isTight, space.bar)
        defer { (space.isTight, space.bar) = before }
        (space.isTight, space.bar) = (true, 678)
        XCTAssertTrue(PageBarRoom.fits("The Quiet Shore"))
        XCTAssertFalse(PageBarRoom.fits(String(repeating: "A long name ", count: 12)))
        space.bar = 266                                             // folded and upright, beside the clock
        XCTAssertTrue(PageBarRoom.fits("Up"))
        XCTAssertFalse(PageBarRoom.fits("The Morning After the Storm"))
        (space.isTight, space.bar) = (false, 402)
        XCTAssertFalse(PageBarRoom.fits("Up"), "an ordinary iPhone has the name over the page")
    }

    /// What changed is told by the file's name and its folders, not by the name twice more.
    func testWhatChangedNamesTheFolders() {
        func told(_ path: String, _ to: String? = nil) -> String {
            ActivityView.detail(Changes.Event(at: nil, kind: to == nil ? "added" : "moved", path: path, toPath: to, size: nil))
        }
        XCTAssertEqual(told("Documents/Tax/2025.pdf"), "Documents/Tax")
        XCTAssertEqual(told("2025.pdf"), "Top folder")
        XCTAssertEqual(told("Documents/Tax/2025.pdf", "Archive/2025.pdf"), "Documents/Tax → Archive")
        XCTAssertEqual(told("Archive/2025.pdf", "2025.pdf"), "Archive → Top folder")
        XCTAssertEqual(told("Documents/scan.pdf", "Taxes/2025.pdf"), "Documents → Taxes/2025.pdf", "one that got another name says it")
        XCTAssertEqual(told("Documents/Letters/Old.txt", "_to_delete/Documents/Letters/Old.txt"), "Documents/Letters → Trash")
    }

    /// Within half a year a day needs no year.
    func testADaySoonToCome() throws {
        let now = Date.now, soon = try XCTUnwrap(Calendar.current.date(byAdding: .day, value: 30, to: now))
        let far = try XCTUnwrap(Calendar.current.date(byAdding: .day, value: 400, to: now))
        let year = { (day: Date) in String(Calendar.current.component(.year, from: day)) }
        XCTAssertFalse(try XCTUnwrap(Upkeep.dayAhead(soon)).contains(year(soon)))
        XCTAssertTrue(try XCTUnwrap(Upkeep.dayAhead(far)).contains(year(far)))
        XCTAssertNil(Upkeep.dayAhead(nil))
    }

    // ---------------------------------------------------------------- on a screen

    /// A page's list on a window of this size, and the rows that are drawn in it, by the list they're in.
    private func lists(_ size: CGSize, isTight: Bool, _ page: some View) async throws -> [[CGRect]] {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let space = Space.shared, before = (space.isTight, space.width)
        (space.isTight, space.width) = (isTight, size.width)
        defer { (space.isTight, space.width) = before }
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: size)
        window.rootViewController = UIHostingController(rootView: page)
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func found(_ view: UIView) -> [UICollectionView] { (view as? UICollectionView).map { [$0] } ?? view.subviews.flatMap(found) }
        // There, and staying as it is: a Mac with a lot to do takes its time
        var now: [[CGRect]] = [], last = now
        for _ in 0..<40 {
            try await Task.sleep(for: .milliseconds(300))
            (last, now) = (now, found(window).map { list in list.visibleCells.map { list.convert($0.frame, to: window) } }.sorted { ($0.first?.minX ?? 0) < ($1.first?.minX ?? 0) })
            if !now.isEmpty, now.allSatisfy({ !$0.isEmpty }), now == last { break }
        }
        return try XCTUnwrap(now.isEmpty ? nil : now, "no list was ever drawn")
    }

    func testAPagesListStandsInTwoColumns() async throws {
        let page = CardForm {
            SettingsIntro(text: "What this page is for")
            Section("One") { ForEach(0..<4) { Text("Row \($0)") } }
            Section("Two") { ForEach(0..<4) { Text("Row \($0)") } }
        }
        let open = try await lists(CGSize(width: 951, height: 669), isTight: true, page)
        XCTAssertEqual(open.map(\.count), [4, 4])
        XCTAssertLessThan(open[0].map(\.maxX).max() ?? 0, open[1].map(\.minX).min() ?? 0)
        XCTAssertGreaterThan(open[0][0].width, 380, "each has half of the screen, but for what the window keeps clear at its sides")
        XCTAssertLessThan(open[0].map(\.minY).min() ?? 0, 100, "what the page is for stands at the foot: the rows begin at the top")
        let folded = try await lists(CGSize(width: 466, height: 678), isTight: true, page)
        XCTAssertEqual(folded.map(\.count), [8])
    }

    func testAnOrdinaryIPhoneKeepsItsMeasure() async throws {
        let page = CardList {
            SettingsIntro(text: "What this page is for")
            Section("One") { ForEach(0..<6) { Text("Row \($0)") } }
        }
        let list = try await lists(CGSize(width: 402, height: 874), isTight: false, page)
        XCTAssertEqual(list.map(\.count), [6])
        XCTAssertEqual(list[0][0].minX, 16, accuracy: 4.1)
        let space = Space.shared, before = space.isTight
        defer { space.isTight = before }
        space.isTight = false
        XCTAssertEqual([Space.edge, Space.gap], [16, 14])
        space.isTight = true
        XCTAssertEqual([Space.edge, Space.gap], [12, 10])
    }

    /// A page that is one short list has it in columns; a list to arrange by hand stays one list, with the rest beside it.
    func testOneListInColumns() async throws {
        let pages = try await lists(CGSize(width: 951, height: 669), isTight: true, CardList { Section { ForEach(0..<9) { Text("Page \($0)") } } })
        XCTAssertEqual(pages.map(\.count), [5, 4])
        let arranged = try await lists(CGSize(width: 951, height: 669), isTight: true, CardPair {
            Section { ForEach(0..<5) { Text("Mine \($0)") }.onMove { _, _ in } }
        } others: {
            Section { ForEach(0..<7) { Text("More \($0)") } }
        } last: {
            Section { Text("As it started") }
        })
        XCTAssertEqual(arranged.map(\.count), [6, 7])
    }

    /// Two-step sign-in is one card: what can be done about it stands under how it is, and not across the screen from that.
    func testWhatCanBeDoneStandsUnderWhatItIsAbout() async throws {
        for (isOn, rows) in [(true, 3), (false, 2)] {
            FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.with(["twofa": isOn], in: FakeNAS.alex)])]
            let session = await FakeApp(for: self).opened()
            let card = try await lists(CGSize(width: 951, height: 669), isTight: true, NavigationStack { TwoStepView() }.environment(session))
            XCTAssertEqual(card.map(\.count), [rows])
        }
    }

    /// What the NAS has sent so far, and how high its rows and their card are.
    @Observable final class Come {
        var rows: [String] = []
        @ObservationIgnored var frames: [String: CGRect] = [:]
        @ObservationIgnored var card = CGRect.zero
    }

    private struct ComingRows: View {
        struct One: Identifiable { var id: String }
        var come: Come

        var body: some View {
            if come.rows.isEmpty { ProgressView() } else {
                Upkeep.Scroll {
                    Upkeep.Rows(items: come.rows.map(One.init), least: 310, isShort: true) { one in
                        GlanceRow(icon: "laptopcomputer", title: one.id, detail: "What there is to say of it takes one line across the page, and two in half of it") {
                            if one.id == come.rows.first { Chip(text: "this one") }
                        }
                        .cardRow(tight: true)
                        .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { come.frames[one.id] = $0 }
                    }
                    .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { come.card = $0 }
                }
            }
        }
    }

    /// On a page that comes up while an iPhone is on its side, or a folding one is open, two rows stand beside each other, and what they
    /// say takes a line more than across the page. A grid that makes its rows as they scroll into view cut off the last one then.
    func testACardIsAsHighAsItsRows() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        for (width, count, across) in [(951.0, 3, 2), (951, 5, 2), (669, 4, 2), (843, 3, 2), (466, 3, 1)] {
            let window = UIWindow(windowScene: scene), come = Come()
            window.frame = CGRect(x: 0, y: 0, width: width, height: 669)
            let page = UIHostingController(rootView: ComingRows(come: come))
            page.safeAreaRegions = []      // the widths are the room there is: the folding iPhone keeps some of a window at one side
            window.rootViewController = page
            window.makeKeyAndVisible()
            defer { window.isHidden = true; window.rootViewController = nil }
            try await Task.sleep(for: .milliseconds(300))
            come.rows = (1...count).map { "Row \($0)" }
            // There, and staying as they are
            var last: [CGRect] = [], same = 0
            for _ in 0..<60 where same < 4 {
                try await Task.sleep(for: .milliseconds(100))
                let now = come.frames.values.sorted { ($0.minY, $0.minX) < ($1.minY, $1.minX) } + [come.card]
                same = come.frames.count == count && now == last ? same + 1 : 0
                last = now
            }
            let lines = Dictionary(grouping: come.frames.values) { $0.minY.rounded() }
            XCTAssertEqual(lines.count, (count + across - 1) / across, "how many lines they stand in, \(width) wide")
            XCTAssertEqual(come.card.height, lines.values.map { $0.map(\.height).max() ?? 0 }.reduce(0, +), accuracy: 2, "\(count) rows, \(width) wide")
        }
    }

    /// A button on the page itself can be told from the page in both looks, whatever the accent. `soft` can't in the light one.
    func testAChipOnThePageCanBeSeen() {
        let theme = Theme.shared, was = theme.pick
        defer { theme.pick = was }
        func light(_ color: Color, _ look: ColorScheme) -> Double {
            var values = EnvironmentValues()
            values.colorScheme = look
            let its = color.resolve(in: values)
            return 0.2126 * Double(its.linearRed) + 0.7152 * Double(its.linearGreen) + 0.0722 * Double(its.linearBlue) + 0.05
        }
        for accent in Theme.accents {
            theme.pick = accent.hex
            for look in [ColorScheme.light, .dark] {
                let two = [light(theme.softOnPage, look), light(Theme.bg, look)]
                XCTAssertGreaterThan(two.max()! / two.min()!, 1.12, "\(accent.name), \(look)")
            }
        }
    }
}
