import Charts
import SwiftUI

// Analytics' Network card, the web app's: what Nasby sends and receives just now, and over a day, a week,
// a month or a year, by why and by where. Its answers are in NasbyClient+Insight.swift.

// MARK: - Words

extension Insight.Network {
    /// Under the card: what's counted and since when, or that nothing has been yet.
    static func foot(since: String?) -> String {
        guard let since else { return "Builds up from now: Nasby started counting today." }
        let day = Dates.parse(since).map { DueChip.date($0) } ?? since
        return "Counts what Nasby itself sends and receives since \(day). Updates, and a connected AI or email service, aren't counted."
    }

    /// What a point is called: its hour, day or month as the NAS's clock had it ("2027-01-01T14:00:00+01:00"),
    /// wherever it's read. `full` is for the table and the line under the chart, which stand by themselves.
    static func name(_ t: String, _ range: Insight.NetworkRange, full: Bool = false, locale: Locale = .current) -> String {
        let parts = t.prefix(13).split { $0 == "-" || $0 == "T" }.compactMap { Int($0) }
        var utc = Calendar(identifier: .gregorian)
        utc.timeZone = .gmt
        guard parts.count == 4, let date = utc.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2], hour: parts[3])) else { return t }
        var style = Date.FormatStyle(locale: locale, calendar: utc, timeZone: .gmt)
        switch range {
        case .day: style = full ? style.month(.abbreviated).day().hour().minute() : style.hour()
        case .week: style = full ? style.weekday(.abbreviated).month(.abbreviated).day() : style.weekday(.abbreviated)
        case .month: style = style.month(.abbreviated).day()
        case .year: style = full ? style.month(.abbreviated).year() : style.month(.abbreviated)
        }
        return date.formatted(style)
    }
}

extension Insight.NetworkNow {
    var isQuiet: Bool { sentPerS.whole <= 0 && receivedPerS.whole <= 0 }

    /// The reason for most of it, by the name the card's legend has for it.
    var reason: String? {
        guard let key = reasons.first else { return nil }
        return Self.labels[key] ?? key
    }

    static let labels = ["stream": "Streaming", "download": "Downloads", "upload": "Uploads", "share": "Shared links",
                         "picture": "Pictures and previews", "page": "Pages and lists", "cloud": "Cloud drives"]
}

// MARK: - The card

extension Insight {
    struct NetworkCard: View {
        var network: Network
        @Binding var range: NetworkRange

        @Environment(Session.self) private var session
        @Environment(\.scenePhase) private var scenePhase
        #if os(macOS)
        @Environment(\.appearsActive) private var appearsActive
        #else
        private var appearsActive: Bool { true }
        #endif
        /// Nil until the NAS has said, and when it couldn't.
        @State private var speed: NetworkNow?
        @State private var isOnScreen = false
        @State private var width: CGFloat = 0
        @State private var touched: String?

        /// The speed is asked for only while somebody can see it.
        private var isWatched: Bool { isOnScreen && appearsActive && scenePhase == .active }

        /// The range of the numbers on the card, which is the one picked once the NAS has answered for it.
        private var shown: NetworkRange { NetworkRange(rawValue: network.range) ?? range }

        /// Each reason keeps its color, whatever else is on the chart.
        private static func color(_ key: String) -> Color {
            switch key {
            case "stream": Color(light: 0x257de0, dark: 0x338ced)
            case "download": Color(light: 0xf47230, dark: 0xe76624)
            case "upload": Color(light: 0x00b894, dark: 0x00a888)
            case "share": Color(light: 0xf2a600, dark: 0xd28e05)
            case "picture": Color(light: 0xee7fac, dark: 0xe24d8b)
            case "page": Color(light: 0x8a8f9c, dark: 0x7d828f)
            default: Color(light: 0x6a55c8, dark: 0x9085e9)
            }
        }

        var body: some View {
            TitledCard(title: "Network") {
                live
                if network.since != nil {
                    Picker("Range", selection: $range) {
                        ForEach(NetworkRange.allCases) { Text($0.title).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .frame(maxWidth: 420, alignment: .leading)
                    .accessibilityIdentifier("networkRange")
                    // Beside each other where there's room, so the card isn't a screen high
                    if width >= 640, !network.drawn.isEmpty {
                        HStack(alignment: .top, spacing: 24) {
                            chart
                            VStack(alignment: .leading, spacing: 14) {
                                totals
                                legend
                                places
                            }
                            .frame(width: 260)
                        }
                    } else {
                        totals
                        if !network.drawn.isEmpty {
                            chart
                            legend
                            places
                        }
                    }
                }
                Insight.Note(Network.foot(since: network.since))
            }
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
            .onScrollVisibilityChange(threshold: 0.01) { isOnScreen = $0 }
            .onDisappear { isOnScreen = false }
            .task(id: isWatched) { await watch() }
        }

        private func watch() async {
            guard isWatched, let client = session.client else {
                speed = nil
                return
            }
            while !Task.isCancelled {
                // By itself: a page left open isn't somebody using it
                let answer = try? await NasbyClient.byItself { try await client.networkNow() }
                if Task.isCancelled { return }
                speed = answer
                try? await Task.sleep(for: .seconds(5))
            }
        }

        // ------------------------------------------------------------ just now

        private var live: some View {
            HStack(spacing: 12) {
                if let speed, !speed.isQuiet {
                    rate("arrow.down", speed.receivedPerS.whole, "Receiving")
                    rate("arrow.up", speed.sentPerS.whole, "Sending")
                    if let reason = speed.reason { Text("· \(reason)").foregroundStyle(Theme.muted) }
                } else {
                    Text(speed == nil ? "—" : "Quiet").foregroundStyle(Theme.muted)
                }
            }
            .font(.subheadline)
            .monospacedDigit()
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("networkNow")
        }

        private func rate(_ icon: String, _ bytes: Int64, _ said: String) -> some View {
            HStack(spacing: 3) {
                Image(systemName: icon).font(.caption.weight(.semibold)).foregroundStyle(Theme.muted).accessibilityLabel(said)
                Text("\(Words.size(bytes) ?? "")/s").fontWeight(.semibold).foregroundStyle(Theme.ink)
            }
        }

        // ------------------------------------------------------------ over the range

        private var totals: some View {
            HStack(alignment: .top, spacing: 28) {
                total("Sent", network.sent.whole)
                total("Received", network.received.whole)
            }
        }

        private func total(_ label: String, _ bytes: Int64) -> some View {
            VStack(alignment: .leading, spacing: 0) {
                Text(label).font(.footnote).foregroundStyle(Theme.muted)
                Text(Words.size(bytes) ?? "").font(.title2.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(1)
            }
            .accessibilityElement(children: .combine)
        }

        /// One slice of one column.
        private struct Slice: Identifiable {
            var at: String
            var key: String
            var bytes: Int64
            var id: String { at + key }
        }

        /// A stacked column to each hour, day or month, also one with nothing in it. A finger on a column reads
        /// it out underneath, and the table under that has them all.
        private var chart: some View {
            let drawn = network.drawn
            let columns = network.points.indices.map { String($0) }
            let slices = zip(columns, network.points).flatMap { at, point in
                drawn.compactMap { reason in point.by[reason.key].map { Slice(at: at, key: reason.key, bytes: $0.whole) } }
            }
            let top = max(1, Double(network.points.map(\.total).max() ?? 0))
            let picked = touched.flatMap { Int($0) }.flatMap { network.points.indices.contains($0) ? network.points[$0] : nil }
            let busiest = network.points.max { $0.total < $1.total }
            return VStack(alignment: .leading, spacing: 8) {
                GeometryReader { box in
                    let room = max(1, box.size.width - 52)
                    let each = room / CGFloat(max(1, columns.count))
                    let every = max(1, Int((46 / each).rounded(.up)))
                    Chart(slices) { slice in
                        BarMark(x: .value("When", slice.at), y: .value("Size", Double(slice.bytes)), width: .fixed(max(2, min(24, each - 2))))
                            .foregroundStyle(Self.color(slice.key).opacity(touched == nil || touched == slice.at ? 1 : 0.4))
                    }
                    .chartXScale(domain: columns)
                    .chartYScale(domain: 0...top)
                    .chartXAxis {
                        AxisMarks(values: columns.enumerated().filter { $0.offset % every == 0 }.map(\.element)) { value in
                            AxisValueLabel {
                                if let at = value.as(String.self).flatMap({ Int($0) }), network.points.indices.contains(at) {
                                    Text(Network.name(network.points[at].t, shown))
                                }
                            }
                            .font(.caption2)
                            .foregroundStyle(Theme.muted)
                        }
                    }
                    .chartYAxis {
                        AxisMarks(position: .leading, values: [0, top / 2, top]) { value in
                            AxisGridLine().foregroundStyle(Theme.line)
                            AxisValueLabel {
                                if let bytes = value.as(Double.self) { Text(Words.size(Insight.Amount.nearest(bytes)) ?? "") }
                            }
                            .font(.caption2)
                            .foregroundStyle(Theme.muted)
                        }
                    }
                    .chartLegend(.hidden)
                    .chartXSelection(value: $touched)
                }
                // Room for the top amount, which sits half above the line it names
                .padding(.top, 8)
                .frame(height: 170)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Network: " + drawn.map { "\($0.label) \(Words.size($0.total) ?? "")" }.joined(separator: ", "))
                Insight.Reading(words: picked.map(told) ?? busiest.map { "Most in \(Network.name($0.t, shown, full: true)): \(Words.size($0.total) ?? "")" } ?? "",
                                live: picked != nil)
                Insight.Numbers(columns: [shown == .day ? "Hour" : shown == .year ? "Month" : "Day", "Total"],
                                rows: network.points.reversed().map { [Network.name($0.t, shown, full: true), Words.size($0.total) ?? ""] })
            }
        }

        /// A column in words: what it comes to, and the three reasons for most of it, which is what two lines hold.
        private func told(_ point: Network.Point) -> String {
            let by = network.drawn.map { (label: $0.label, bytes: point.by[$0.key]?.whole ?? 0) }
                .filter { $0.bytes > 0 }.sorted { $0.bytes > $1.bytes }.prefix(3)
                .map { "\($0.label) \(Words.size($0.bytes) ?? "")" }
            return "\(Network.name(point.t, shown, full: true)): \(Words.size(point.total) ?? "")" + (by.isEmpty ? "" : " · " + by.joined(separator: ", "))
        }

        private var legend: some View {
            VStack(alignment: .leading, spacing: 6) {
                ForEach(network.drawn) { reason in
                    row(Self.color(reason.key), reason.label, reason.total)
                }
            }
        }

        private func row(_ color: Color, _ label: String, _ bytes: Int64) -> some View {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                RoundedRectangle(cornerRadius: 3, style: .continuous).fill(color).frame(width: 10, height: 10).accessibilityHidden(true)
                NameAndAmount(spacing: 22) {
                    Text(label).font(.subheadline).foregroundStyle(Theme.ink)
                } amount: {
                    Text(Words.size(bytes) ?? "").font(.footnote).monospacedDigit().foregroundStyle(Theme.muted).lineLimit(1)
                }
            }
            .accessibilityElement(children: .combine)
        }

        // ------------------------------------------------------------ where

        private var places: some View {
            let home = network.places.home.whole, outside = network.places.outside.whole
            let parts = [Insight.Part(name: "At home", bytes: home, look: .own), Insight.Part(name: "Outside", bytes: outside, look: .unmeasured)]
            return VStack(alignment: .leading, spacing: 8) {
                Insight.SpaceBar(parts: parts.filter { $0.bytes > 0 },
                                 spoken: "At home \(Words.size(home) ?? ""), Outside \(Words.size(outside) ?? "")")
                Flow(spacing: 16, lineSpacing: 5) {
                    ForEach(parts) { part in
                        HStack(spacing: 6) {
                            RoundedRectangle(cornerRadius: 3, style: .continuous).fill(Insight.color(part)).frame(width: 10, height: 10)
                                .accessibilityHidden(true)
                            Text(part.name).font(.subheadline).foregroundStyle(Theme.ink)
                            Text(Words.size(part.bytes) ?? "").font(.footnote).monospacedDigit().foregroundStyle(Theme.muted)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
            }
        }
    }
}
