import SwiftUI

/// The timeline on its page: only the rows near the screen are drawn, between two stretches of nothing as high as
/// all the others, so the page is as long as the whole library from the start. When what stands above is laid out
/// anew, the page is moved by as much, and what was looked at stays where it was.
struct TimelineScroll<Lead: View, Tile: View, Heading: View, Foot: View>: View {
    var model: Timeline
    var size: PhotoTile.Size
    /// The year stands above its first month.
    var byYear = false
    /// The NAS counts by month, so the page knows how long it is: it can be jumped through.
    var jumps = true
    /// Which months to fetch, and how far into each.
    var want: ([String: Int]) -> Void
    /// The month in view, by its place.
    @Binding var month: Int
    /// The end of what's on the page is near.
    var nearEnd: (Bool) -> Void = { _ in }
    /// Whether the page is moving: what's read meanwhile waits with its layout.
    var moving: (Bool) -> Void = { _ in }
    @ViewBuilder var lead: Lead
    /// A photo, in the frame it's given: the month's place, and its own in the month.
    @ViewBuilder var tile: (MonthSection, Int, Shot) -> Tile
    @ViewBuilder var heading: (MonthSection) -> Heading
    @ViewBuilder var foot: Foot

    @State private var width: CGFloat = 0
    /// Which stretch of the page the rows are drawn for.
    @State private var slice = 0
    @State private var position = ScrollPosition()
    @State private var place = Place()
    @State private var scroller = Scroller()
    @State private var hiding: Task<Void, Never>?
    @State private var resting: Task<Void, Never>?
    @ScaledMetric(relativeTo: .headline) private var headingHeight: CGFloat = 40

    /// Noted beside the page: nothing is drawn anew for it.
    private final class Place {
        /// How far down the timeline the top of what's visible is.
        var top: CGFloat = 0
        var viewport: CGFloat = 800
        var lead: CGFloat = 0
        var layout: TimelineLayout?
        var bucket = Int.min
        var scrubbing = false
    }

    private static var stretch: CGFloat { 300 }

    private var style: TimelineLayout.Style {
        let room = max(1, width)
        var out = TimelineLayout.Style(width: room, heading: headingHeight.rounded(), yearHeading: byYear ? (headingHeight * 0.9).rounded() : 0)
        // On a wide screen of an iPad's or a Mac's each photo keeps its own shape. An iPhone's tiles are square
        if (ThisDevice.isPad || ThisDevice.isMac) && room >= 600 {
            out.rowHeight = (PhotoTile.least(size, in: room) * 1.7).rounded()
        } else {
            out.columns = max(1, Int((room + out.gap) / (PhotoTile.least(size, in: room) + out.gap)))
        }
        return out
    }

    /// Everything the layout is made of. Another one: it's made anew.
    private struct Key: Equatable {
        var version: Int
        var style: TimelineLayout.Style
    }

    var body: some View {
        let layout = TimelineLayout(model.sections, style: style)
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                lead.onGeometryChange(for: CGFloat.self) { $0.size.height } action: { place.lead = $0 }
                // A stack, not a group: with no rows yet there must still be something to measure
                VStack(spacing: 0) {
                    if width > 0 { rows(layout) }
                }
                // Never as wide as the rows ask for: theirs is the width from before. It would stay when a phone is folded, or was
                // shown wider for a moment in the background
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .topLeading)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0.rounded(.down) }
                foot
            }
            .frame(maxWidth: .infinity, alignment: .topLeading)
            .padding(.horizontal, Space.edge)
            .padding(.bottom, 28)
            // On a Mac the years stand at the right edge, beside the pictures and not on them
            .padding(.trailing, ThisDevice.isMac && jumps ? 36 : 0)
            .pageWidth()
        }
        .scrollPosition($position)
        .onScrollGeometryChange(for: CGFloat.self) { $0.containerSize.height } action: { _, now in
            place.viewport = now
            report(layout)
        }
        .onScrollGeometryChange(for: CGFloat.self) { $0.contentOffset.y + $0.contentInsets.top } action: { _, now in
            moved(to: now - place.lead)
        }
        .onScrollGeometryChange(for: Bool.self) { $0.contentSize.height - $0.visibleRect.maxY < 1200 } action: { _, near in nearEnd(near) }
        .onScrollPhaseChange { _, phase in
            moving(phase != .idle)
            if phase == .idle {
                model.settle()
                hideSoon()
            } else {
                show()
            }
        }
        .onChange(of: Key(version: model.version, style: layout.style), initial: true) { anew(layout) }
        .overlay(alignment: .trailing) {
            if jumps {
                DateHandle(scroller: scroller, years: ThisDevice.isMac ? Self.years(model.sections, layout) : [], drag: scrub, end: land, step: step)
            }
        }
    }

    private func rows(_ layout: TimelineLayout) -> some View {
        let from = CGFloat(slice) * Self.stretch
        let rows = layout.rows(in: max(0, from - place.viewport)...max(0, from + Self.stretch + place.viewport * 2))
        let before = rows.first?.y ?? 0, after = rows.last.map { layout.height - $0.y - $0.height } ?? layout.height
        return VStack(alignment: .leading, spacing: 0) {
            Color.clear.frame(height: max(0, before))
            ForEach(rows) { row in
                if model.sections.indices.contains(row.month) {
                    // Handed on as it is now: a tile may be drawn once more after the months have changed
                    let section = model.sections[row.month]
                    if row.isHeading {
                        VStack(alignment: .leading, spacing: 0) {
                            if row.year {
                                Text(section.year).font(.title2.weight(.bold)).foregroundStyle(Theme.ink).accessibilityAddTraits(.isHeader)
                            }
                            heading(section)
                        }
                        .frame(height: row.height, alignment: .bottomLeading)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        line(row, of: section, gap: layout.style.gap)
                    }
                }
            }
            Color.clear.frame(height: max(0, after))
        }
    }

    /// One place in a row: a photo, or where one will be.
    private struct Slot: Identifiable {
        var id: String
        var index: Int
        var width: CGFloat
        var shot: Shot?
    }

    private func line(_ row: TimelineLayout.Row, of section: MonthSection, gap: CGFloat) -> some View {
        let slots = row.widths.enumerated().map { n, width in
            let index = row.first + n, shot = section.shots.indices.contains(index) ? section.shots[index] : nil
            return Slot(id: shot?.id ?? "\(section.id):\(index)", index: index, width: width, shot: shot)
        }
        return HStack(spacing: gap) {
            ForEach(slots) { slot in
                Group {
                    if let shot = slot.shot {
                        tile(section, slot.index, shot)
                    } else {
                        RoundedRectangle(cornerRadius: 6, style: .continuous).fill(Theme.shared.chip).accessibilityHidden(true)
                    }
                }
                .frame(width: max(0, slot.width), height: row.tile)
            }
        }
        .padding(.bottom, gap)
    }

    // ---------------------------------------------------------------- where the page is

    private func moved(to top: CGFloat) {
        place.top = top
        let slice = max(0, Int(top / Self.stretch))
        if slice != self.slice { self.slice = slice }
        guard let layout = place.layout else { return }
        scroller.fraction = fraction(layout)
        let bucket = Int(top / 100)
        if bucket != place.bucket {
            place.bucket = bucket
            report(layout)
        }
    }

    private func fraction(_ layout: TimelineLayout) -> CGFloat {
        let way = layout.height + place.lead - place.viewport
        return way > 0 ? min(1, max(0, (place.top + place.lead) / way)) : 0
    }

    /// Says which month is in view, and what's near enough to be fetched.
    private func report(_ layout: TimelineLayout, fetch: Bool = true) {
        let top = max(0, place.top)
        if let at = layout.month(at: top + layout.style.heading) {
            if at != month { month = at }
            scroller.label = model.sections.indices.contains(at) ? model.sections[at].title : ""
            scroller.value = model.sections.indices.contains(at) ? "\(model.sections[at].title), \(model.sections[at].count.formatted())" : ""
        }
        scroller.isLong = layout.height > place.viewport * 1.5
        // While the handle is dragged nothing is fetched for the months that fly by: see `scrub`
        if fetch, !place.scrubbing { want(layout.wanted(in: max(0, top - place.viewport)...(top + place.viewport * 2.5))) }
    }

    /// The page is laid out anew: what was at the top of the screen stays there.
    private func anew(_ layout: TimelineLayout) {
        if let old = place.layout, place.top > 1, old.height > 0, let anchor = old.anchor(at: place.top), let y = layout.y(of: anchor), abs(y - place.top) > 0.5 {
            place.top = y
            position.scrollTo(y: y + place.lead)
            slice = max(0, Int(y / Self.stretch))
        }
        place.layout = layout
        scroller.fraction = fraction(layout)
        report(layout)
    }

    // ---------------------------------------------------------------- jumping

    private func show() {
        hiding?.cancel()
        if !scroller.isShown { scroller.isShown = true }
    }

    private func hideSoon() {
        hiding?.cancel()
        hiding = Task {
            try? await Task.sleep(for: .seconds(1.5))
            if !Task.isCancelled, !place.scrubbing { scroller.isShown = false }
        }
    }

    private func go(to y: CGFloat, _ layout: TimelineLayout) {
        place.top = y
        slice = max(0, Int(y / Self.stretch))
        position.scrollTo(y: y + place.lead)
    }

    /// The handle is at this share of its way. What it rests on is fetched, and nothing it passes.
    private func scrub(_ share: CGFloat) {
        guard let layout = place.layout else { return }
        place.scrubbing = true
        show()
        go(to: max(0, share * (layout.height + place.lead - place.viewport) - place.lead), layout)
        scroller.fraction = share
        report(layout, fetch: false)
        resting?.cancel()
        resting = Task {
            try? await Task.sleep(for: .milliseconds(300))
            guard !Task.isCancelled, let now = place.layout else { return }
            place.scrubbing = false
            report(now)
            place.scrubbing = true
        }
    }

    private func land() {
        resting?.cancel()
        place.scrubbing = false
        if let layout = place.layout { report(layout) }
        hideSoon()
    }

    /// A month newer (1) or older (-1), for VoiceOver.
    private func step(_ by: Int) {
        guard let layout = place.layout else { return }
        let at = min(model.sections.count - 1, max(0, month - by))
        go(to: layout.y(of: at), layout)
        report(layout)
    }

    /// Where each year begins, as a share of the page.
    private static func years(_ sections: [MonthSection], _ layout: TimelineLayout) -> [DateHandle.Year] {
        var out: [DateHandle.Year] = []
        for (i, section) in sections.enumerated() where section.month != "undated" && out.last?.name != section.year {
            out.append(DateHandle.Year(name: section.year, share: layout.height > 0 ? layout.y(of: i) / layout.height : 0))
        }
        return out
    }
}

/// What the handle shows. Its own, so scrolling draws only the handle anew.
@MainActor @Observable
final class Scroller {
    var fraction: CGFloat = 0
    var label = ""
    var value = ""
    var isShown = false
    var isLong = false
}

/// The small handle at the right edge while the timeline is scrolled: dragged, it jumps through the months, with
/// the month beside it. On a Mac, as in the web app, the years stand down the edge.
struct DateHandle: View {
    struct Year: Identifiable {
        var name: String
        var share: CGFloat
        var id: String { name }
    }

    var scroller: Scroller
    var years: [Year]
    var drag: (CGFloat) -> Void
    var end: () -> Void
    var step: (Int) -> Void
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver
    @State private var dragging = false
    #if os(macOS)
    @State private var hovering = false
    #endif

    private static let grip: CGFloat = 44

    var body: some View {
        GeometryReader { room in
            let way = max(1, room.size.height - Self.grip)
            let y = way * scroller.fraction
            ZStack(alignment: .topTrailing) {
                #if os(macOS)
                rail(way: way)
                #endif
                if scroller.isLong {
                    grip(y: y, way: way)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topTrailing)
            .coordinateSpace(.named("handle"))
        }
        .padding(.vertical, 6)
        .frame(width: 260)
    }

    private var isShown: Bool { scroller.isShown || dragging || voiceOver || ThisDevice.isMac }

    private func grip(y: CGFloat, way: CGFloat) -> some View {
        HStack(spacing: 10) {
            if dragging {
                Text(scroller.label)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 14).padding(.vertical, 8)
                    .background(Theme.shared.fill, in: Capsule())
                    .fixedSize()
                    .allowsHitTesting(false)
            }
            Group {
                #if os(macOS)
                Capsule().fill(Theme.shared.fill).frame(width: 5, height: 30).frame(width: Self.grip, height: Self.grip, alignment: .trailing)
                #else
                Image(systemName: "chevron.up.chevron.down")
                    .font(.footnote.weight(.bold))
                    .foregroundStyle(Theme.ink)
                    .frame(width: 30, height: 40)
                    .background(.regularMaterial, in: UnevenRoundedRectangle(topLeadingRadius: 20, bottomLeadingRadius: 20))
                    .frame(width: Self.grip, height: Self.grip, alignment: .trailing)
                #endif
            }
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 0, coordinateSpace: .named("handle"))
                .onChanged {
                    dragging = true
                    drag(min(1, max(0, ($0.location.y - Self.grip / 2) / way)))
                }
                .onEnded { _ in
                    dragging = false
                    end()
                })
            .accessibilityElement()
            .accessibilityLabel("Date")
            .accessibilityValue(scroller.value)
            .accessibilityAdjustableAction { step($0 == .increment ? 1 : -1) }
            .accessibilityIdentifier("dateHandle")
        }
        .offset(y: y)
        .opacity(isShown ? 1 : 0)
        .allowsHitTesting(isShown)
        .animation(.easeOut(duration: 0.2), value: isShown)
    }

    #if os(macOS)
    private func rail(way: CGFloat) -> some View {
        var last: CGFloat = -100
        let shown = years.filter { year in
            let y = year.share * way
            guard y - last >= 16 else { return false }
            last = y
            return true
        }
        return ZStack(alignment: .topTrailing) {
            ForEach(shown) { year in
                Text(year.name).font(.caption).foregroundStyle(Theme.muted).padding(.trailing, 10)
                    .offset(y: year.share * way + 14)
            }
        }
        .frame(width: 44, alignment: .topTrailing)
        .frame(maxHeight: .infinity, alignment: .topTrailing)
        .contentShape(Rectangle())
        .gesture(DragGesture(minimumDistance: 0, coordinateSpace: .named("handle"))
            .onChanged {
                dragging = true
                drag(min(1, max(0, ($0.location.y - Self.grip / 2) / way)))
            }
            .onEnded { _ in
                dragging = false
                end()
            })
        .accessibilityHidden(true)
    }
    #endif
}
