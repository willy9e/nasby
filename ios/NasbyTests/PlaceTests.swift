import SwiftUI
import XCTest
@testable import Nasby

/// When an iPhone is folded, opened or turned, a page goes on where it was, however many columns it has now.
/// No server needed.
@MainActor
final class PlaceTests: XCTestCase {
    /// An iPhone Duo's pages when it's folded, open, and open and upright.
    private static let folded = CGSize(width: 466, height: 678), open = CGSize(width: 951, height: 669), tall = CGSize(width: 669, height: 951)
    /// Another iPhone's.
    private static let upright = CGSize(width: 402, height: 874), onItsSide = CGSize(width: 874, height: 402)

    private func window(_ size: CGSize, _ page: some View) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: size)
        window.rootViewController = UIHostingController(rootView: page)
        window.makeKeyAndVisible()
        return window
    }

    private func scroll(in view: UIView) -> UIScrollView? {
        if let one = view as? UIScrollView, one.bounds.height > 200, one.window != nil { return one }
        return view.subviews.lazy.compactMap { self.scroll(in: $0) }.first
    }

    private func isAtItsBeginning(_ window: UIWindow) throws -> Bool {
        let page = try XCTUnwrap(scroll(in: window))
        return abs(page.contentOffset.y + page.adjustedContentInset.top) < 1
    }

    /// Waits until nothing moves on it any more.
    private func rest(_ window: UIWindow) async throws {
        var last = CGPoint(x: -1, y: -1), same = 0
        for _ in 0..<80 where same < 5 {
            try await Task.sleep(for: .milliseconds(80))
            let page = scroll(in: window), now = CGPoint(x: page?.contentOffset.y ?? -1, y: page?.contentSize.height ?? -1)
            same = now == last ? same + 1 : 0
            last = now
        }
    }

    private func go(_ window: UIWindow, to y: CGFloat) async throws {
        let page = try XCTUnwrap(scroll(in: window))
        page.setContentOffset(CGPoint(x: 0, y: y), animated: true)
        for _ in 0..<60 where abs(page.contentOffset.y - y) > 1 { try await Task.sleep(for: .milliseconds(100)) }
        try await rest(window)
        // Not with a row at the top of which half is hidden: then it's anybody's guess whether that's on top or the next one
        let edge = page.contentOffset.y + page.adjustedContentInset.top
        if marks(in: page).contains(where: { $0.tag <= 90_000 && abs($0.convert($0.bounds, to: page).midY - edge) < 10 }) {
            page.contentOffset.y -= 14
            try await rest(window)
        }
    }

    private func make(_ window: UIWindow, _ size: CGSize) async throws {
        window.frame.size = size
        try await rest(window)
    }

    // ---------------------------------------------------------------- pages with something on them that's found again

    /// Something that's found on the screen by its number.
    private struct Mark: UIViewRepresentable {
        var id: Int
        func makeUIView(context: Context) -> UILabel { UILabel() }
        func updateUIView(_ label: UILabel, context: Context) { label.tag = id + 1 }
    }

    private func marks(in view: UIView) -> [UILabel] {
        if view.isHidden || view.alpha < 0.05 { return [] }
        if let label = view as? UILabel, label.tag > 0 { return [label] }
        return view.subviews.flatMap { marks(in: $0) }
    }

    /// The first row that's in sight by half at least.
    private func top(_ window: UIWindow) -> [Int] {
        guard let page = scroll(in: window) else { return [] }
        let edge = page.contentOffset.y + page.adjustedContentInset.top
        let all = marks(in: page).map { (id: $0.tag - 1, frame: $0.convert($0.bounds, to: page)) }.filter { $0.id < 90_000 && $0.frame.midY >= edge - 0.5 }
        let first = all.map(\.frame.minY).min() ?? 0
        return all.filter { abs($0.frame.minY - first) < 1 }.map(\.id).sorted()
    }

    /// How many rows stand beside each other on it.
    private func across(_ window: UIWindow) throws -> Int {
        let page = try XCTUnwrap(scroll(in: window))
        return Set(marks(in: page).filter { $0.tag <= 90_000 }.map { $0.convert($0.bounds, to: page).minX.rounded() }).count
    }

    /// Folds, opens and turns it, and looks whether that's still on top each time.
    private func fold(_ window: UIWindow, _ sizes: [CGSize], at place: Int? = nil, line: UInt = #line) async throws {
        for size in sizes {
            try await make(window, size)
            let now = top(window)
            if let place { XCTAssertTrue(now.contains(place), "\(place) was on top, and at \(size.width) it's \(now)", line: line) }
        }
    }

    @MainActor @Observable final class Pages {
        var items = (0..<3000).map(\.self)
        /// The narrowest a row may be.
        var least: CGFloat = 300
        @ObservationIgnored var bodies = 0
    }

    private struct One: Identifiable { var id: Int }

    /// A long list, as in Review's history, with something above and below that's none.
    private struct Rows: View {
        var pages: Pages
        /// How high that is.
        var around: CGFloat = 150
        /// How high a row is. They aren't all the same otherwise.
        var high: CGFloat?

        var body: some View {
            let _ = (pages.bodies += 1)
            NavigationStack {
                Upkeep.Scroll {
                    Strip { ForEach(90_000..<90_040, id: \.self) { Mark(id: $0).frame(width: 90, height: around) } }
                    if !pages.items.isEmpty {
                        Upkeep.Rows(items: pages.items.map { One(id: $0) }, least: pages.least) { Mark(id: $0.id).frame(height: high ?? 50 + CGFloat($0.id % 3) * 8) }
                    }
                    Strip { ForEach(90_040..<90_080, id: \.self) { Mark(id: $0).frame(width: 90, height: around) } }
                }
                .keepsPlace { pages.items }
                .navigationTitle("Page").navigationBarTitleDisplayMode(.inline)
            }
        }
    }

    func testALongListGoesOnWhereItWas() async throws {
        let pages = Pages(), window = try window(Self.folded, Rows(pages: pages))
        defer { window.isHidden = true; window.rootViewController = nil }
        try await rest(window)
        // Nobody has moved it: it stays at its beginning, with all that's above its rows
        try await fold(window, [Self.open, Self.folded])
        XCTAssertTrue(try isAtItsBeginning(window))
        let before = pages.bodies
        try await go(window, to: 60000)
        XCTAssertEqual(pages.bodies, before, "nothing is drawn anew while it's scrolled")
        let on = top(window)
        XCTAssertEqual(on.count, 1)
        try await fold(window, [Self.open, Self.tall, Self.folded], at: on.first)
        XCTAssertEqual(top(window), on)
        // At once, as a tap on the clock takes it to its top: nobody has a finger on it then
        let page = try XCTUnwrap(scroll(in: window))
        page.contentOffset.y = 15000
        try await rest(window)
        try await fold(window, [Self.open, Self.folded], at: top(window).first)
        page.contentOffset.y = -page.adjustedContentInset.top
        try await rest(window)
        try await fold(window, [Self.open, Self.folded])
        XCTAssertTrue(try isAtItsBeginning(window))
        // Of others altogether, what's in their place
        try await go(window, to: 12000)
        pages.items = (10_000..<13_000).map(\.self)
        try await rest(window)
        try await fold(window, [Self.open, Self.folded], at: top(window).first)
        // And a few rows on from where it was put back. What's in the middle of them may be what iOS names first, before and after
        for _ in 0..<3 {
            try await go(window, to: page.contentOffset.y + 130)
            try await fold(window, [Self.open, Self.folded], at: top(window).first)
        }
        // What was on top has gone: then it's what came after it
        let gone = try XCTUnwrap(top(window).first)
        pages.items.removeAll { $0 == gone }
        try await fold(window, [Self.open, Self.folded], at: gone + 1)
    }

    /// What stands above a list can fill the screen, as a locked folder's folders do above its files. Somebody who went back up to it
    /// stays there.
    func testWhatIsAboveAListStaysInSight() async throws {
        let window = try window(Self.folded, Rows(pages: Pages(), around: 1500))
        defer { window.isHidden = true; window.rootViewController = nil }
        try await rest(window)
        func down() throws -> CGFloat { try XCTUnwrap(scroll(in: window).map { $0.contentOffset.y + $0.adjustedContentInset.top }) }
        // To its top as a tap on the clock takes it there, to the middle of what's above, and to its top at once
        for (y, animated) in [(0, true), (600, true), (0, false)] as [(CGFloat, Bool)] {
            try await go(window, to: 30000)
            try await fold(window, [Self.open, Self.folded], at: top(window).first)
            let page = try XCTUnwrap(scroll(in: window))
            page.setContentOffset(CGPoint(x: 0, y: y - page.adjustedContentInset.top), animated: animated)
            try await rest(window)
            let before = try down()
            XCTAssertLessThan(before, 900, "only what's above the list is in sight")
            for size in [Self.open, Self.folded] {
                try await make(window, size)
                XCTAssertEqual(try down(), before, accuracy: 60, "at \(size.width)")
            }
        }
        // And from its second row to right above it in one go: the first one never was in sight
        try await go(window, to: 1400)
        let page = try XCTUnwrap(scroll(in: window)), first = try XCTUnwrap(marks(in: page).first { $0.tag == 1 })
        page.contentOffset.y = first.convert(first.bounds, to: page).minY + 40 - page.adjustedContentInset.top
        try await rest(window)
        XCTAssertEqual(top(window), [1])
        page.contentOffset.y -= page.bounds.height - page.adjustedContentInset.top - page.adjustedContentInset.bottom + 60
        try await rest(window)
        let before = try down()
        for size in [Self.open, Self.folded] {
            try await make(window, size)
            XCTAssertEqual(try down(), before, accuracy: 60, "right above it, at \(size.width)")
        }
    }

    /// With very large text a cover is higher than the folded screen. Between two of them neither is in sight by half.
    func testAPlaceBetweenTwoThingsHigherThanTheScreenIsKept() async throws {
        let window = try window(Self.folded, Rows(pages: Pages(), high: 1000))
        defer { window.isHidden = true; window.rootViewController = nil }
        try await rest(window)
        try await go(window, to: 40_000)
        let page = try XCTUnwrap(scroll(in: window)), room = page.bounds.height - page.adjustedContentInset.top
        let next = try XCTUnwrap(marks(in: page).filter { $0.tag <= 90_000 }.max { $0.tag < $1.tag }), its = next.convert(next.bounds, to: page).minY
        let on = next.tag - 1
        // Down to it, and back up until a little less than half the screen is the one before it
        for y in [300, -40, room * -0.55] { try await go(window, to: its + y - page.adjustedContentInset.top) }
        try await fold(window, [Self.open], at: on)
    }

    /// And somebody who went on past its end stays near that.
    func testWhatIsBelowAListStaysNear() async throws {
        let window = try window(Self.folded, Rows(pages: Pages(), around: 1500))
        defer { window.isHidden = true; window.rootViewController = nil }
        try await rest(window)
        let page = try XCTUnwrap(scroll(in: window))
        // To its last rows, and on from there. iOS only guesses how high it all is until it has been there
        func end() -> CGFloat { page.contentSize.height + page.adjustedContentInset.bottom - page.bounds.height }
        for left in [3000, 0] as [CGFloat] {
            for _ in 0..<12 where abs(page.contentOffset.y - end() + left) > 1 { try await go(window, to: end() - left) }
        }
        XCTAssertEqual(top(window), [], "only what's below the list is in sight")
        for size in [Self.open, Self.folded] {
            try await make(window, size)
            XCTAssertGreaterThan(top(window).first ?? 3000, 2950, "at \(size.width)")
        }
    }

    /// The rows can get other columns while the page is as wide as it was: with other text, or when they waited for something that
    /// was open over them.
    func testOtherColumnsAloneKeepThePlaceToo() async throws {
        let pages = Pages(), window = try window(Self.open, Rows(pages: pages))
        defer { window.isHidden = true; window.rootViewController = nil }
        try await rest(window)
        try await go(window, to: 30000)
        let on = try XCTUnwrap(top(window).first)
        // As many of these fit on each iPhone, whatever it keeps free at the sides
        for (least, count) in [(500, 1), (250, 3), (350, 2)] as [(CGFloat, Int)] {
            XCTAssertNotEqual(try across(window), count)
            pages.least = least
            try await rest(window)
            XCTAssertEqual(try across(window), count)
            let now = top(window)
            XCTAssertTrue(now.contains(on), "\(on) was on top, and with rows of \(least) it's \(now)")
        }
        // It was folded while something was open over them: then they only change once that's closed
        pages.least = 150
        try await fold(window, [Self.folded], at: on)
        pages.least = 300
        try await rest(window)
        XCTAssertEqual(top(window), [on])
        try await fold(window, [Self.open], at: on)
        // Another list in its place begins at its top, though it has the same rows in it: after nothing, or after a single row
        for (few, wait) in [([], 60), ([1500], 900)] as [([Int], Int)] {
            pages.items = few
            try await Task.sleep(for: .milliseconds(wait))
            pages.items = (500..<3000).map(\.self)
            try await rest(window)
            XCTAssertTrue(try isAtItsBeginning(window), "after \(few)")
        }
    }

    /// As Photos is: pictures under the day they were taken, which stays at the top, below the page's bar.
    private struct Pictures: View {
        static let days = [7, 90, 31, 200, 3, 150]
        /// How high the name of every other day is. With large text some take two lines.
        var high: CGFloat = 30
        @State private var width: CGFloat = 0

        func named(_ day: Int) -> CGFloat { day % 2 == 0 ? 30 : high }

        var body: some View {
            ScrollView {
                LazyVGrid(columns: PhotoTile.columns(.nearest(0), in: width), spacing: PhotoTile.gap, pinnedViews: .sectionHeaders) {
                    ForEach(Self.days.indices, id: \.self) { day in
                        Section {
                            ForEach((0..<Self.days[day]).map { "s\(day * 1000 + $0)" }, id: \.self) { Mark(id: Int($0.dropFirst()) ?? 0).aspectRatio(1, contentMode: .fill) }
                        } header: {
                            Text("Day \(day)").font(.headline).frame(maxWidth: .infinity, alignment: .leading).frame(height: named(day))
                        }
                    }
                }
                .scrollTargetLayout()
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
                .padding(.horizontal, 12)
            }
            .keepsPlace(under: { (named((Int($0.dropFirst()) ?? 0) / 1000), PhotoTile.side(.nearest(0), in: width)) }) {
                Self.days.indices.flatMap { day in (0..<Self.days[day]).map { "s\(day * 1000 + $0)" } }
            }
            // A bar's own is another on each iPhone, and iOS makes it smaller while somebody scrolls
            .safeAreaInset(edge: .top, spacing: 0) { Color.clear.frame(height: 60) }
        }
    }

    func testPicturesGoOnWhereTheyWere() async throws {
        let window = try window(Self.folded, Pictures())
        defer { window.isHidden = true; window.rootViewController = nil }
        try await rest(window)
        try await fold(window, [Self.open, Self.folded])
        XCTAssertTrue(try isAtItsBeginning(window))
        try await go(window, to: 7000)
        let on = top(window)
        XCTAssertGreaterThan(on.count, 1)
        try await fold(window, [Self.open, Self.folded, Self.tall, Self.open, Self.folded], at: on.first)
        XCTAssertEqual(top(window), on)
    }

    /// The day's name lies over what has gone by. What was on top comes back below it, and isn't half hidden under it.
    func testThePictureOnTopStandsBelowItsDay() async throws {
        let page = Pictures(high: 52), window = try window(Self.folded, page)
        defer { window.isHidden = true; window.rootViewController = nil }
        try await rest(window)
        for y in [2500, 7000] as [CGFloat] {
            try await go(window, to: y)
            let on = try XCTUnwrap(top(window).first)
            for size in [Self.open, Self.folded, Self.tall, Self.folded] {
                try await make(window, size)
                let scroll = try XCTUnwrap(scroll(in: window)), its = try XCTUnwrap(marks(in: scroll).first { $0.tag == on + 1 }, "\(size)")
                let down = its.convert(its.bounds, to: scroll).minY - scroll.contentOffset.y - scroll.adjustedContentInset.top
                XCTAssertEqual(down, page.named(on / 1000), accuracy: 1.5, "\(on) at \(size)")
            }
        }
    }

    // ---------------------------------------------------------------- a folder

    /// A NAS with one folder.
    private final class Folder: URLProtocol {
        static let answer = Locked("")
        static let config = Locked("")
        static func config(roomy: Bool) -> String { #"{"ui": {"browse.roomy": \#(roomy)}, "version": "0.40.0", "me": {"owner": true, "name": "Owner", "role": "owner"}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []}"# }

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            let known = ["/api/browse": Self.answer.value, "/api/health": #"{"ok": true, "version": "0.40.0"}"#, "/api/config": Self.config.value]
            guard let url = request.url, let http = HTTPURLResponse(url: url, statusCode: known[url.path] == nil ? 404 : 200, httpVersion: "HTTP/1.1",
                                                                    headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data((known[url.path] ?? "").utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func folder(_ size: CGSize, folders: Int, files: Int, pages: Router, roomy: Bool) async throws -> UIWindow {
        Folder.config.value = Folder.config(roomy: roomy)
        let all = (0..<folders).map { #"{"name": "Folder \#($0)", "files": 3, "bytes": 1000}"# }
        let items = (0..<files).map { #"{"id": \#($0 + 1), "path": "Media/File \#($0).txt", "name": "File \#($0).txt", "ext": ".txt", "kind": "document", "size": 1000}"# }
        Folder.answer.value = #"{"path": "Media", "folders": [\#(all.joined(separator: ","))], "files": [\#(items.joined(separator: ","))]}"#
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Folder.self]
        let session = Session(signedInTo: NasbyClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup)))
        let window = try window(size, TabPages(router: pages) { BrowseView(path: "Media") }.environment(TabRowState()).environment(session))
        for _ in 0..<100 where !(scroll(in: window) is UICollectionView) { try await Task.sleep(for: .milliseconds(100)) }
        try await rest(window)
        return window
    }

    /// How far apart the tops of the files' rows are, and those of the folders' tiles. Files are the two-line rows, one under the other, or with the account's "Roomy rows" the fuller ones beside each other.
    private var filesApart: CGFloat = 56
    private static let foldersApart: CGFloat = 70
    /// How many files stand beside each other on a page as wide, as one with nothing else on it has shown.
    private var beside: [CGFloat: Int] = [:]

    /// The first row of a folder that's in sight by half at least: whether it's one of folders, and which are in it. The rows of
    /// each kind are all as high.
    private func row(_ window: UIWindow, folders: Int, files: Int) throws -> (isOfFolders: Bool, of: Range<Int>) {
        let page = try XCTUnwrap(scroll(in: window)), top = page.contentOffset.y + page.adjustedContentInset.top - 0.5
        if let list = page as? UICollectionView {
            let at = try XCTUnwrap(list.indexPathsForVisibleItems.sorted().first { (list.layoutAttributesForItem(at: $0)?.frame.midY ?? 0) >= top })
            guard folders > 0, at.section == 0 else { return (false, at.item..<at.item + 1) }
            let each = Self.each(folders, in: CGFloat(list.numberOfItems(inSection: 0)))
            return (true, at.item * each..<(at.item + 1) * each)
        }
        // Without what's above and below the rows
        let high = page.contentSize.height - 20, width = page.bounds.width
        func first(from begin: CGFloat, _ apart: CGFloat) -> Int { max(0, Int(((top - begin) / apart - 0.45).rounded(.up))) }
        if files == 0 {
            let each = Self.each(folders, in: (high / Self.foldersApart).rounded()), n = first(from: 2, Self.foldersApart)
            return (true, n * each..<(n + 1) * each)
        }
        // Two-line rows have the width to themselves
        if folders == 0 { beside[width] = filesApart == 56 ? 1 : Self.each(files, in: (high / filesApart).rounded()) }
        let each = try XCTUnwrap(beside[width]), begin = high - CGFloat((files + each - 1) / each) * filesApart
        guard begin < top + filesApart / 2 else { return (true, 0..<folders) }
        let n = first(from: begin, filesApart)
        return (false, n * each..<(n + 1) * each)
    }

    private static func each(_ count: Int, in rows: CGFloat) -> Int { max(1, Int((CGFloat(count) / max(1, rows)).rounded(.up))) }

    /// Whether a folder is a List in it: by the room its page has. iPhones keep more or less of a window free at the sides.
    private func isNarrow(_ window: UIWindow) throws -> Bool { try XCTUnwrap(scroll(in: window)).safeAreaLayoutGuide.layoutFrame.width < 640 }

    /// A list on a narrow screen, and tiles or rows beside each other on a wide one.
    func testAFolderGoesOnWhereItWas() async throws {
        // How many are in it, how far down it's looked at, and on which iPhone
        let cases: [(Int, Int, CGFloat, [CGSize])] = [(0, 600, 5000, [Self.folded, Self.open, Self.tall]), (300, 0, 5000, [Self.upright, Self.onItsSide]),
                                                     (40, 300, 4000, [Self.folded, Self.open, Self.tall])]
        for (roomy, (folders, files, y, sizes)) in [false, true].flatMap({ roomy in cases.map { (roomy, $0) } }) {
            if filesApart != (roomy ? 72 : 56) { (filesApart, beside) = (roomy ? 72 : 56, [:]) }
            let pages = Router(), window = try await folder(sizes[0], folders: folders, files: files, pages: pages, roomy: roomy)
            defer { window.isHidden = true; window.rootViewController = nil }
            XCTAssertTrue(scroll(in: window) is UICollectionView)
            // Nobody has moved it: it stays at its beginning
            for size in [sizes[1], sizes[0]] {
                try await make(window, size)
                XCTAssertTrue(try isAtItsBeginning(window))
            }
            try await go(window, to: y)
            let on = try row(window, folders: folders, files: files)
            func isThere(_ word: String) throws {
                let now = try row(window, folders: folders, files: files)
                XCTAssertTrue(now.isOfFolders == on.isOfFolders && now.of.contains(on.of.lowerBound), "\(on) was on top, and \(word) it's \(now)")
            }
            for size in sizes.dropFirst() + sizes.prefix(1) {
                try await make(window, size)
                XCTAssertEqual(scroll(in: window) is UICollectionView, try isNarrow(window), "at \(size.width)")
                if size != Self.tall { XCTAssertEqual(try isNarrow(window), size != sizes[1], "both kinds are looked at") }
                try isThere("at \(size.width)")
            }
            // Opened and folded while another page lies over it, and left as it is
            for size in [sizes[1], sizes[0], sizes[0]] {
                pages.push(Pushed { Text("Page") })
                for _ in 0..<60 where pages.stack?.viewControllers.count != 2 || pages.stack?.transitionCoordinator != nil { try await Task.sleep(for: .milliseconds(50)) }
                window.frame.size = size
                try await Task.sleep(for: .milliseconds(300))
                pages.back(to: 0)
                for _ in 0..<60 where pages.stack?.viewControllers.count != 1 || pages.stack?.transitionCoordinator != nil { try await Task.sleep(for: .milliseconds(50)) }
                try await rest(window)
                try isThere("back at \(size.width)")
            }
        }
    }
}
