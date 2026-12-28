import SwiftUI

/// Where a page is, by what's in sight of it. It's noted beside the page and not in it: nothing is drawn anew for it while
/// somebody scrolls.
@MainActor
final class KeptPlace<ID: Hashable> {
    /// What was in sight when the page last held still. Nothing while it's a List.
    private var noted: Set<ID> = []
    /// What's in sight now, or was last. iOS doesn't always tell it in its order.
    private var seen: [ID] = []
    /// None of it is in sight now, and how far the page has been scrolled since.
    private var isOut = false
    private var way: CGFloat = 0
    /// The first of it when the page had just been put back where it was, and how far it has been scrolled since.
    private var landed: ID?
    private var gone: CGFloat = 0
    private var isLooking = false
    private var isPutting = false
    /// What's in sight of a List.
    private var rows: Set<ID> = []
    private var told: Set<ID> = []
    private var isTelling = false
    /// How high the page is between its bar and what lies over its foot. That's what iOS goes by: something is in sight while its
    /// middle is there.
    fileprivate var height: CGFloat = 0

    fileprivate func sees(_ ids: [ID]) {
        isOut = ids.isEmpty
        if !isOut { seen = ids }
        look()
    }

    fileprivate func moves(by way: CGFloat) {
        self.way = isOut ? self.way + way : way
        gone += way
        if isOut || landed != nil { look() }
    }

    private func look() {
        guard !isLooking else { return }
        isLooking = true
        Task {
            // A page that gets other columns tells what's in sight with those before it tells how wide it is
            try? await Task.sleep(for: .milliseconds(200))
            isLooking = false
            guard !isPutting, rows.isEmpty, let now = seen.first else { return }
            // Nothing is in sight while another page lies over it, and it's still where it was, nor between two things that are higher
            // than the page. When it has gone up by more than the page is high, it went past the first of all, though that was never in
            // sight: somebody is at what stands above, and that's left as it is. And once it was put back it goes by what was noted
            // before, until somebody scrolls or there's something else: what's to be on top is rarely the first of its row now
            if isOut, way < -max(44, height) {
                (noted, landed) = ([], nil)
            } else if now != landed || abs(gone) > 8 {
                (noted, landed) = (Set(seen), nil)
            }
            if !isOut { way = 0 }
        }
    }

    fileprivate func sees(row id: ID, _ isSeen: Bool) {
        if isSeen { told.insert(id) } else { told.remove(id) }
        guard !isTelling else { return }
        isTelling = true
        // Once they all have: when another page opens over the list, all of its rows go and it's still where it was
        Task {
            isTelling = false
            if !told.isEmpty { rows = told }
        }
    }

    /// What was on top, of all there is on the page. Nil at its beginning, which is left as it is for what stands above.
    private func top(of all: [ID]) -> ID? {
        let top = all.first(where: noted.contains)
        return top == all.first ? nil : top
    }

    fileprivate func goesBack(_ all: [ID]) -> ID? {
        // It was a List until now
        if !rows.isEmpty { (noted, rows, told) = (rows, [], []) }
        // What comes after nothing is another list, and that begins at its top
        if all.isEmpty { (noted, seen) = ([], []) }
        let top = top(of: all)
        isPutting = top != nil
        return top
    }

    fileprivate func isBack() {
        // iOS may have said last that there's nothing, though it's there
        if isOut { seen = [] }
        (isPutting, isOut, way, landed, gone) = (false, false, 0, seen.first, 0)
    }

    fileprivate func entersList(_ all: [ID]) -> ID? {
        defer { (noted, seen) = ([], []) }
        return top(of: all)
    }
}

extension View {
    /// For a page that has more columns the wider it is: when the iPhone is folded, opened or turned it goes on where it was. iOS
    /// keeps how far down it was scrolled, and with another number of columns something else is there. The page's grids are
    /// `.scrollTargetLayout()`, and `all` is what they show, in its order. It's only asked for when the page gets another width, or its
    /// `Upkeep.Rows` other columns.
    /// `under` is for a page where something stays at the top, as the month does over Photos: how high that is over the one that comes
    /// back on top, and that one itself. It stands below it then, or half of it would be hidden.
    func keepsPlace<ID: Hashable & Sendable>(under: @escaping (ID) -> (CGFloat, CGFloat) = { _ in (0, 0) }, _ all: @escaping () -> [ID]) -> some View {
        modifier(KeepsPlace(place: KeptPlace(), all: all, row: { top, _ in top }, under: under))
    }

    /// The same for a page that's a List at other times, which begins at the same `place` then. `row` is what has a thing in it in
    /// a page this wide.
    func keepsPlace<ID: Hashable & Sendable>(_ place: KeptPlace<ID>, _ all: @escaping () -> [ID], row: @escaping (ID, CGFloat) -> ID) -> some View {
        modifier(KeepsPlace(place: place, all: all, row: row))
    }

    /// For the List: it begins where the page was before it was one.
    func begins<ID: Hashable>(at place: KeptPlace<ID>, _ all: @escaping () -> [ID], row: @escaping (ID) -> ID) -> some View {
        ScrollViewReader { page in
            onAppear { if let top = place.entersList(all()) { page.scrollTo(row(top), anchor: .top) } }
        }
    }

    /// For the List's rows, each of which says itself whether it's in sight.
    func tells<ID: Hashable>(_ place: KeptPlace<ID>?, of id: ID) -> some View {
        onScrollVisibilityChange(threshold: 0.5) { place?.sees(row: id, $0) }.onDisappear { place?.sees(row: id, false) }
    }
}

/// How many of a page's rows fit beside each other, however many there are. It can change while the page is as wide as it was: with
/// other text, or when they waited with that until what was open over them had been closed.
struct RowsAbreast: PreferenceKey {
    static let defaultValue = 0
    static func reduce(value: inout Int, nextValue: () -> Int) { value = max(value, nextValue()) }
}

private struct KeepsPlace<ID: Hashable & Sendable>: ViewModifier {
    @State var place: KeptPlace<ID>
    var all: () -> [ID]
    var row: (ID, CGFloat) -> ID
    var under: (ID) -> (CGFloat, CGFloat) = { _ in (0, 0) }
    @State private var width: CGFloat = 0
    @State private var position = ScrollPosition()
    @State private var putting: Task<Void, Never>?

    func body(content: Content) -> some View {
        content
            .scrollPosition($position)
            .onScrollTargetVisibilityChange(idType: ID.self) { place.sees($0) }
            // Without the insets already
            .onScrollGeometryChange(for: CGFloat.self) { $0.containerSize.height } action: { place.height = $1 }
            // From its beginning, or it would seem to move as its bar comes and goes
            .onScrollGeometryChange(for: CGFloat.self) { $0.contentOffset.y + $0.contentInsets.top } action: { place.moves(by: $1 - $0) }
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { now in
                width = now
                goBack()
            }
            // Whatever it was before: iOS doesn't tell each of them as a page comes up
            .onPreferenceChange(RowsAbreast.self) { _ in goBack() }
    }

    private func goBack() { if width > 0, let top = place.goesBack(all()) { put(row(top, width)) } }

    /// Where what's to be on top goes. iOS puts a point of it on the same point of the page, so for a place a little below the page's
    /// top that's worked out from how high both are.
    private func at(_ top: ID) -> UnitPoint {
        let (above, its) = under(top), room = place.height - its
        return above > 0 && room > above ? UnitPoint(x: 0.5, y: above / room) : .top
    }

    private func put(_ top: ID) {
        position.scrollTo(id: top, anchor: at(top))
        putting?.cancel()
        putting = Task {
            // Twice, for iOS only guesses how high all is that stands above until some of it has been there. And then it's
            // let go of, or the page would be held there
            for again in [true, false] {
                try? await Task.sleep(for: .milliseconds(50))
                if Task.isCancelled { return }
                position = ScrollPosition()
                try? await Task.sleep(for: .milliseconds(50))
                if Task.isCancelled { return }
                if again { position.scrollTo(id: top, anchor: at(top)) } else { place.isBack() }
            }
        }
    }
}
