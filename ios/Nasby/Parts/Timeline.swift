import SwiftUI

// The Photos timeline by month: what's in each month, what of that is here, and where on the page everything stands.
// All of it is laid out from the NAS's counts before any photo has come, so the page can be scrolled and jumped
// through to any month, and only what's near the screen is fetched and held.

/// One month of the timeline.
struct MonthSection: Identifiable, Equatable {
    /// "2026-12" or "undated". Read a page at a time, a month that comes twice gets a number after it.
    var id: String
    var month: String
    /// How many the NAS says it has.
    var listed: Int
    /// Those of them that are here, from the newest on with none skipped.
    var shots: [Shot] = []
    /// Where to read on. Nil with `shots` empty: from its newest.
    var after: String?
    /// All of it has come.
    var whole = false
    /// Each one's width ÷ height, kept when the photos are let go, so the page stays as it was.
    var shapes: [CGFloat] = []
    /// Shapes that have come and wait for the page to be at rest.
    var coming: [CGFloat]?

    var count: Int { whole ? shots.count : max(listed, shots.count) }

    static func shape(_ shot: Shot) -> CGFloat {
        guard let ratio = shot.ratio, ratio > 0, ratio.isFinite else { return 4.0 / 3 }
        return CGFloat(min(3, max(0.5, ratio)))
    }

    /// "2026-12" for a photo's day, by the clock it was taken by.
    static func key(_ date: Date?) -> String {
        guard let date else { return "undated" }
        let parts = Calendar(identifier: .gregorian).dateComponents([.year, .month], from: date)
        return String(format: "%04d-%02d", parts.year ?? 0, parts.month ?? 0)
    }

    static func date(_ month: String) -> Date? {
        let parts = month.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 2 else { return nil }
        return Calendar(identifier: .gregorian).date(from: DateComponents(year: parts[0], month: parts[1], day: 1))
    }

    /// "December 2026", or "Undated".
    var title: String {
        guard let date = Self.date(month) else { return "Undated" }
        return date.formatted(.dateTime.month(.wide).year())
    }

    /// "Dec 2026", for where there's little room.
    var shortTitle: String {
        guard let date = Self.date(month) else { return "Undated" }
        return date.formatted(.dateTime.month(.abbreviated).year())
    }

    var year: String { String(month.prefix(4)) }

    /// Which of the photos are the first of their day, and so carry its date: none without one.
    static func firstsOfDays(_ shots: [Shot], calendar: Calendar = .current) -> Set<Int> {
        var out = Set<Int>(), last: DateComponents?
        for (i, shot) in shots.enumerated() {
            let day = shot.taken.map { calendar.dateComponents([.year, .month, .day], from: $0) }
            if let day, day != last { out.insert(i) }
            last = day
        }
        return out
    }
}

/// Where everything stands on the page, worked out from the counts.
struct TimelineLayout: Equatable {
    struct Style: Equatable {
        var width: CGFloat
        var gap: CGFloat = PhotoTile.gap
        /// Square tiles: how many stand across.
        var columns = 4
        /// Rows with each photo's own shape, on a wide screen: how high they are about.
        var rowHeight: CGFloat?
        var heading: CGFloat = 40
        /// Above the month that begins a year, where the headings are asked for by year.
        var yearHeading: CGFloat = 0
    }

    /// One row of the page: a month's name, or some of its tiles.
    struct Row: Identifiable, Equatable {
        var id: String
        /// Which month, by its place.
        var month: Int
        var y: CGFloat
        /// With the gap under it.
        var height: CGFloat
        /// The first photo of the row, by its place in the month.
        var first = 0
        /// How wide each tile is. Nothing: it's the month's name.
        var widths: [CGFloat] = []
        var isHeading: Bool { widths.isEmpty }
        /// How high the tiles are.
        var tile: CGFloat = 0
        /// The year stands above the month's name.
        var year = false
    }

    private struct Block: Equatable {
        var y: CGFloat
        var height: CGFloat
        var heading: CGFloat
        var year: Bool
        /// Rows laid out one by one, by the shapes that are known.
        var own: [(first: Int, widths: [CGFloat], tile: CGFloat)]
        /// The rest, in rows that are all alike.
        var from: Int
        var count: Int
        var across: Int
        var tile: CGFloat
        var wide: CGFloat

        static func == (a: Block, b: Block) -> Bool {
            a.y == b.y && a.height == b.height && a.from == b.from && a.count == b.count && a.across == b.across && a.own.count == b.own.count
                && zip(a.own, b.own).allSatisfy { $0.first == $1.first && $0.tile == $1.tile }
        }
    }

    private var blocks: [Block] = []
    private(set) var height: CGFloat = 0
    var style: Style
    private(set) var ids: [String] = []

    init(_ sections: [MonthSection], style: Style) {
        self.style = style
        ids = sections.map(\.id)
        var y: CGFloat = 0, year = ""
        for section in sections {
            let newYear = style.yearHeading > 0 && section.month != "undated" && section.year != year
            year = section.year
            let heading = style.heading + (newYear ? style.yearHeading : 0)
            var block = Block(y: y, height: heading, heading: heading, year: newYear, own: [], from: 0, count: section.count, across: 1, tile: 0, wide: 0)
            let gap = style.gap, width = max(1, style.width)
            if let target = style.rowHeight {
                var start = 0, sum: CGFloat = 0
                for (i, shape) in section.shapes.prefix(block.count).enumerated() {
                    sum += shape
                    let room = width - gap * CGFloat(i - start)
                    guard sum * target >= room else { continue }
                    let tall = room / sum
                    block.own.append((start, section.shapes[start...i].map { $0 * tall }, tall))
                    block.height += tall + gap
                    (start, sum) = (i + 1, 0)
                }
                // The last of a month that's all here stands as it is, not stretched across
                if start < section.shapes.count, section.shapes.count >= block.count, start < block.count {
                    block.own.append((start, section.shapes[start..<min(section.shapes.count, block.count)].map { $0 * target }, target))
                    block.height += target + gap
                    start = block.count
                }
                block.from = start
                block.across = max(1, Int((width + gap) / (target * 4 / 3 + gap)))
                block.tile = target
            } else {
                block.across = max(1, style.columns)
                block.tile = (width - gap * CGFloat(block.across - 1)) / CGFloat(block.across)
            }
            block.wide = (width - gap * CGFloat(block.across - 1)) / CGFloat(block.across)
            let left = max(0, block.count - block.from)
            block.height += CGFloat((left + block.across - 1) / block.across) * (block.tile + gap)
            blocks.append(block)
            y += block.height
        }
        height = y
    }

    /// The month at a height of the page, by its place.
    func month(at y: CGFloat) -> Int? {
        guard !blocks.isEmpty else { return nil }
        var low = 0, high = blocks.count - 1
        while low < high {
            let mid = (low + high + 1) / 2
            if blocks[mid].y <= y { low = mid } else { high = mid - 1 }
        }
        return low
    }

    func y(of month: Int) -> CGFloat { blocks.indices.contains(month) ? blocks[month].y : 0 }

    /// A month's rows, with its name first.
    private func rows(of at: Int, in range: ClosedRange<CGFloat>, into out: inout [Row]) {
        let block = blocks[at], gap = style.gap, id = ids[at]
        var y = block.y
        func take(_ row: Row) {
            if row.y + row.height > range.lowerBound, row.y <= range.upperBound { out.append(row) }
        }
        take(Row(id: id, month: at, y: y, height: block.heading, year: block.year))
        y += block.heading
        for row in block.own {
            take(Row(id: "\(id):\(row.first)", month: at, y: y, height: row.tile + gap, first: row.first, widths: row.widths, tile: row.tile))
            y += row.tile + gap
        }
        let tall = block.tile + gap
        guard block.count > block.from, tall > 0 else { return }
        let lines = (block.count - block.from + block.across - 1) / block.across
        var line = max(0, Int((range.lowerBound - y) / tall))
        while line < lines, y + CGFloat(line) * tall <= range.upperBound {
            let first = block.from + line * block.across
            take(Row(id: "\(id):\(first)", month: at, y: y + CGFloat(line) * tall, height: tall, first: first,
                     widths: Array(repeating: block.wide, count: min(block.across, block.count - first)), tile: block.tile))
            line += 1
        }
    }

    /// The rows that have any of themselves within these heights, in their order and with none left out between.
    func rows(in range: ClosedRange<CGFloat>) -> [Row] {
        guard var at = month(at: range.lowerBound) else { return [] }
        var out: [Row] = []
        while at < blocks.count, blocks[at].y <= range.upperBound {
            rows(of: at, in: range, into: &out)
            at += 1
        }
        return out
    }

    /// What's to be fetched for what stands within these heights: how many of each month, from its newest.
    func wanted(in range: ClosedRange<CGFloat>) -> [String: Int] {
        var out: [String: Int] = [:]
        for row in rows(in: range) where !row.isHeading {
            out[ids[row.month]] = max(out[ids[row.month]] ?? 0, row.first + row.widths.count)
        }
        return out
    }

    /// What stands at a height of the page, to be found again when the page has been laid out anew: the month, the
    /// photo that begins the row, and how far into the row. Nil photo: the month's name.
    struct Anchor: Equatable {
        var month: String
        var first: Int?
        var into: CGFloat
    }

    func anchor(at y: CGFloat) -> Anchor? {
        guard let row = rows(in: y...y).last(where: { $0.y <= y }) else { return nil }
        return Anchor(month: ids[row.month], first: row.isHeading ? nil : row.first, into: y - row.y)
    }

    func y(of anchor: Anchor) -> CGFloat? {
        guard let at = ids.firstIndex(of: anchor.month) else { return nil }
        let block = blocks[at]
        guard let first = anchor.first else { return block.y + min(anchor.into, block.heading) }
        var rows: [Row] = []
        // Only the rows about that photo: a month can have thousands
        let tall = block.tile + style.gap
        var y = block.y + block.heading
        for row in block.own {
            if first >= row.first, first < row.first + row.widths.count { return y + min(anchor.into, row.tile) }
            y += row.tile + style.gap
        }
        let line = CGFloat(max(0, first - block.from) / max(1, block.across))
        self.rows(of: at, in: (y + line * tall)...(y + line * tall), into: &rows)
        return min(y + line * tall + min(anchor.into, block.tile), block.y + max(0, block.height - 1))
    }
}

/// What the timeline has of the NAS's months. It's given the way to fetch, so it can be tried without a NAS.
@MainActor @Observable
final class Timeline {
    /// How many photos are held before those far from the screen are let go.
    static let room = 4000

    private(set) var sections: [MonthSection] = []
    /// All that's here, newest first.
    private(set) var shots: [Shot] = []
    /// Goes up with every change: the page is laid out anew.
    private(set) var version = 0
    /// Goes up when it starts over: an answer to what was asked before is dropped.
    @ObservationIgnored private(set) var round = 0

    typealias Fetch = (_ month: String, _ after: String?) async throws -> (shots: [Shot], after: String?)

    func clear() {
        round += 1
        sections = []
        changed()
    }

    private func changed() {
        shots = sections.flatMap(\.shots)
        version += 1
    }

    /// The months as the NAS counts them.
    func set(_ months: [PhotoMonth]) {
        round += 1
        sections = months.filter { $0.n > 0 }.map { MonthSection(id: $0.month, month: $0.month, listed: $0.n) }
        changed()
    }

    /// A NAS that only reads a page at a time: the months are made of what has come.
    func set(shots all: [Shot]) {
        var out: [MonthSection] = [], used: [String: Int] = [:]
        for shot in all {
            let key = MonthSection.key(shot.taken)
            if out.last?.month != key {
                used[key, default: 0] += 1
                out.append(MonthSection(id: used[key] == 1 ? key : "\(key)#\(used[key] ?? 0)", month: key, listed: 0, whole: true))
            }
            out[out.count - 1].shots.append(shot)
            out[out.count - 1].shapes.append(MonthSection.shape(shot))
        }
        sections = out
        changed()
    }

    /// A month's next photos. `hold` is that the page is moving and mustn't be laid out anew over them yet.
    func readOn(_ id: String, mode: SensitiveMode, hold: (Int) -> Bool = { _ in false }, _ fetch: Fetch) async throws {
        let mine = round
        guard let section = sections.first(where: { $0.id == id }), !section.whole else { return }
        let got = try await fetch(section.month, section.after)
        guard mine == round, let at = sections.firstIndex(where: { $0.id == id }), sections[at].after == section.after, !sections[at].whole else { return }
        var now = sections[at]
        var had = Set(now.shots.flatMap { [$0.id, $0.checksum ?? $0.id] })
        now.shots += PhotosView.fresh(got.shots, seen: &had, mode: mode)
        // The same place to read on from again would go round for ever
        now.whole = got.after == nil || got.after == section.after
        now.after = now.whole ? nil : got.after
        let shapes = Self.merged(now.shots, over: now.shapes, whole: now.whole)
        if hold(at) {
            now.coming = shapes
        } else {
            (now.shapes, now.coming) = (shapes, nil)
        }
        now.listed = now.whole ? now.shots.count : max(now.listed, now.shots.count)
        if now.count == 0 { sections.remove(at: at) } else { sections[at] = now }
        changed()
    }

    /// The shapes of what's here, and after them those known from before.
    private static func merged(_ shots: [Shot], over before: [CGFloat], whole: Bool) -> [CGFloat] {
        let own = shots.map(MonthSection.shape)
        return whole || before.count <= own.count ? own : own + before[own.count...]
    }

    /// The page is at rest: what waited is laid out.
    func settle() {
        guard sections.contains(where: { $0.coming != nil }) else { return }
        for i in sections.indices {
            if let coming = sections[i].coming { (sections[i].shapes, sections[i].coming) = (coming, nil) }
        }
        version += 1
    }

    /// The next month to read on in, of those that are wanted: `wanted` says how many of each are to be here.
    func next(_ wanted: [String: Int]) -> String? {
        sections.first { !$0.whole && $0.shots.count < (wanted[$0.id] ?? 0) }?.id
    }

    /// Lets go of the photos of the months farthest from those kept, when there are too many. Their places stay.
    func trim(keeping: Set<String>, picked: Set<String> = [], room: Int = Timeline.room) {
        var held = shots.count
        guard held > room else { return }
        let near = sections.indices.filter { keeping.contains(sections[$0].id) }
        guard !near.isEmpty else { return }
        let far = sections.indices.filter { i in
            !keeping.contains(sections[i].id) && !sections[i].shots.isEmpty && !sections[i].shots.contains { picked.contains($0.id) }
        }.map { i in (i, near.map { abs($0 - i) }.min() ?? 0) }.sorted { $0.1 > $1.1 }
        var any = false
        for (i, _) in far {
            guard held > room else { break }
            held -= sections[i].shots.count
            sections[i].listed = sections[i].count
            (sections[i].shots, sections[i].after, sections[i].whole, any) = ([], nil, false, true)
        }
        if any { changed() }
    }

    /// Read again, for what's new. A month that's here is read again as far as it had got, and the whole is
    /// swapped in at once. True when anything is different.
    @discardableResult
    func renew(_ months: [PhotoMonth], mode: SensitiveMode, fresh: Bool = false, _ fetch: Fetch) async throws -> Bool {
        let mine = round, had = Dictionary(sections.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        var out: [MonthSection] = []
        for month in months where month.n > 0 {
            var next = MonthSection(id: month.month, month: month.month, listed: month.n)
            if let old = had[month.month] {
                if !old.shots.isEmpty, !fresh {
                    var seen = Set<String>(), after: String?
                    repeat {
                        let got = try await fetch(month.month, after)
                        next.shots += PhotosView.fresh(got.shots, seen: &seen, mode: mode)
                        next.whole = got.after == nil || got.after == after
                        after = next.whole ? nil : got.after
                    } while !next.whole && next.shots.count < old.shots.count
                    next.after = after
                    next.shapes = Self.merged(next.shots, over: [], whole: next.whole)
                    if next.whole { next.listed = next.shots.count }
                } else if old.count == month.n, !fresh {
                    next.shapes = old.shapes
                }
            }
            if next.count > 0 { out.append(next) }
        }
        try Task.checkCancellation()
        guard mine == round, out != sections else { return false }
        sections = out
        changed()
        return true
    }

    /// Photos that have gone from the page.
    func drop(_ ids: Set<String>) {
        for i in sections.indices {
            let gone = IndexSet(sections[i].shots.indices.filter { ids.contains(sections[i].shots[$0].id) })
            guard !gone.isEmpty else { continue }
            sections[i].shots.remove(atOffsets: gone)
            sections[i].shapes.remove(atOffsets: gone.filteredIndexSet { $0 < sections[i].shapes.count })
            sections[i].coming?.remove(atOffsets: gone.filteredIndexSet { $0 < (sections[i].coming?.count ?? 0) })
            sections[i].listed = max(sections[i].shots.count, sections[i].listed - gone.count)
        }
        sections.removeAll { $0.count == 0 }
        changed()
    }

    func change(_ ids: Set<String>, _ change: (inout Shot) -> Void) {
        for i in sections.indices { sections[i].shots.change(ids, change) }
        changed()
    }

    // ---------------------------------------------------------------- the viewer

    /// The months that can be swiped through from one of them with nothing missing between: all that are wholly
    /// here on the newer side, and on the older side up to the first that isn't.
    func run(around id: String) -> Range<Int> {
        guard let at = sections.firstIndex(where: { $0.id == id }) else { return 0..<0 }
        var low = at, high = at + 1
        while low > 0, sections[low - 1].whole { low -= 1 }
        while high < sections.count, sections[high - 1].whole, !sections[high].shots.isEmpty { high += 1 }
        return low..<high
    }

    /// What to read so the run goes on to older photos, or to newer ones.
    func more(of run: Range<Int>, older: Bool) -> String? {
        guard !run.isEmpty else { return nil }
        if older {
            let last = run.upperBound - 1
            if !sections[last].whole { return sections[last].id }
            return run.upperBound < sections.count ? sections[run.upperBound].id : nil
        }
        return run.lowerBound > 0 ? sections[run.lowerBound - 1].id : nil
    }
}
