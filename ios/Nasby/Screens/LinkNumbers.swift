import Charts
import SwiftUI

// What a shared link says about who used it, as the web app shows it: a line over the list, the details under
// a link's row, and the two settings below the list.

/// The words for a link's numbers.
enum LinkWords {
    /// "3 on · 71 opens and 19 downloads in the last 30 days". Nil from a NAS that doesn't count them.
    static func summary(_ links: [SharedLink]) -> String? {
        guard links.contains(where: { $0.visitors != nil }) else { return nil }
        let opens = links.reduce(0) { $0 + ($1.opens30 ?? 0) }, downloads = links.reduce(0) { $0 + ($1.downloads30 ?? 0) }
        return "\(links.filter(\.live).count.formatted()) on · \(Upkeep.count(opens, "open", "opens")) and "
            + "\(Upkeep.count(downloads, "download", "downloads")) in the last 30 days"
    }

    /// Where somebody is: "Germany", "Munich, Germany", "Your own network" or "Not known".
    static func place(code: String, name: String, locale: Locale = .current) -> String {
        if code == "-" { return "Your own network" }
        if code.isEmpty { return name.isEmpty ? "Not known" : name }
        let country = locale.localizedString(forRegionCode: code) ?? code
        return name.isEmpty ? country : "\(name), \(country)"
    }

    /// A row's name in one of the four lists. Only rows of where visitors are have a `code`.
    static func name(_ row: ShareStats.Row, isPlace: Bool, locale: Locale = .current) -> String {
        if row.rest == true { return isPlace ? "Elsewhere" : "Others" }
        return isPlace ? place(code: row.code ?? "", name: row.name, locale: locale) : row.name
    }

    /// The line under the lists: when it was opened last and from where, and what wasn't counted.
    static func footnote(_ stats: ShareStats, link: SharedLink, now: Date = .now, calendar: Calendar = .current,
                         locale: Locale = .current) -> String {
        var sentences: [String] = []
        if let last = stats.last {
            var words = "Last opened \(when(last.at, now: now, calendar: calendar, locale: locale))"
            let code = last.code ?? ""
            if code == "-" {
                words += " from your own network"
            } else if !code.isEmpty {
                words += " from \(place(code: code, name: last.name ?? "", locale: locale))"
            }
            sentences.append(words + ".")
        } else if (link.views ?? 0) == 0, (link.downloads ?? 0) == 0 {
            sentences.append("Nobody has opened it yet.")
        }
        if stats.previews == 1 {
            sentences.append("1 preview made by a chat app isn't counted.")
        } else if stats.previews > 1 {
            sentences.append("\(stats.previews.formatted()) previews made by chat apps aren't counted.")
        }
        return sentences.joined(separator: " ")
    }

    /// "today at 09:12", "yesterday at 18:40", "on 3 Dec at 07:05".
    private static func when(_ date: Date, now: Date, calendar: Calendar, locale: Locale) -> String {
        let time = date.formatted(Date.FormatStyle(date: .omitted, time: .shortened, locale: locale, calendar: calendar, timeZone: calendar.timeZone))
        let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: date), to: calendar.startOfDay(for: now)).day
        if days == 0 { return "today at \(time)" }
        if days == 1 { return "yesterday at \(time)" }
        var style = Date.FormatStyle(locale: locale, calendar: calendar, timeZone: calendar.timeZone).day().month(.abbreviated)
        if !calendar.isDate(date, equalTo: now, toGranularity: .year) { style = style.year() }
        return "on \(date.formatted(style)) at \(time)"
    }

    /// A day of the chart, "19 Dec".
    static func day(_ text: String, month: Date.FormatStyle.Symbol.Month = .abbreviated) -> String {
        Dates.day(text)?.formatted(.dateTime.day().month(month)) ?? text
    }

    /// What VoiceOver says of the chart, which has no numbers written on it.
    static func chart(_ days: [ShareStats.Day]) -> String {
        guard let most = days.max(by: { $0.opens + $0.downloads < $1.opens + $1.downloads }), most.opens + most.downloads > 0 else {
            return "No opens or downloads in the last 14 days"
        }
        return "Opens and downloads per day, most on \(day(most.day, month: .wide))"
    }
}

/// The line over the list.
struct LinkSummary: View {
    var text: String

    var body: some View {
        Text(text).font(.footnote).foregroundStyle(Theme.muted).textCase(nil).fixedSize(horizontal: false, vertical: true)
    }
}

/// A link's numbers, under its row. Asked for when they're first shown, and again when the link's counts change.
struct LinkDetails: View {
    var link: SharedLink
    @Environment(Session.self) private var session
    @State private var stats: Loaded<ShareStats> = .waiting
    @State private var width: CGFloat = 0
    /// The narrowest a list of the four may be. Larger type needs more.
    @ScaledMetric(relativeTo: .footnote) private var narrowest = 130.0

    var body: some View {
        Group {
            switch stats {
            case .waiting:
                ProgressView().frame(maxWidth: .infinity, minHeight: 72).accessibilityLabel("Loading")
            case .failed(let words):
                VStack(alignment: .leading, spacing: 6) {
                    Text(words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                    Button("Retry") {
                        stats = .waiting
                        Task { await load() }
                    }
                    .buttonStyle(.borderless).frame(minHeight: 44)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            case .here(let stats):
                shown(stats)
            }
        }
        .padding(.vertical, 4)
        .task(id: [link.views, link.downloads]) { await load() }
    }

    private func load() async {
        let id = link.id
        await session.load($stats) { try await $0.shareStats(id: id) }
    }

    private func shown(_ stats: ShareStats) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            chart(stats)
            lists(stats)
            let footnote = LinkWords.footnote(stats, link: link)
            if !footnote.isEmpty { small(footnote) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
    }

    private func small(_ text: String) -> some View {
        Text(text).font(.caption).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
    }

    private var opensColor: Color { Theme.shared.fill.opacity(0.42) }

    private func chart(_ stats: ShareStats) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            let sent = (Words.size(stats.sent) ?? "") + " sent"
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 12) {
                    legend
                    Spacer(minLength: 8)
                    small(sent).lineLimit(1)
                }
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 12) { legend }
                    small(sent)
                }
            }
            Chart(stats.days, id: \.day) { day in
                // Downloads first: they're the foot of the bar
                BarMark(x: .value("Day", day.day), y: .value("Downloads", day.downloads))
                    .foregroundStyle(Theme.shared.fill)
                BarMark(x: .value("Day", day.day), y: .value("Opens", day.opens))
                    .foregroundStyle(opensColor)
            }
            .chartXAxis(.hidden)
            .chartYAxis(.hidden)
            .chartLegend(.hidden)
            .chartYScale(domain: 0...max(1, stats.days.map { $0.opens + $0.downloads }.max() ?? 1))
            .frame(height: 72)
            .overlay(alignment: .bottom) { Theme.line.frame(height: 1) }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(LinkWords.chart(stats.days))
            if let first = stats.days.first, let last = stats.days.last {
                HStack {
                    Text(LinkWords.day(first.day))
                    Spacer()
                    Text(LinkWords.day(last.day))
                }
                .font(.caption2).foregroundStyle(Theme.muted)
            }
        }
    }

    @ViewBuilder private var legend: some View {
        small("Last 14 days").lineLimit(1)
        key("Opens", opensColor)
        key("Downloads", Theme.shared.fill)
    }

    private func key(_ words: String, _ color: Color) -> some View {
        HStack(spacing: 5) {
            RoundedRectangle(cornerRadius: 2).fill(color).frame(width: 8, height: 8).accessibilityHidden(true)
            small(words).lineLimit(1)
        }
    }

    private struct Ranked {
        var title: String
        var rows: [ShareStats.Row]
        var isPlace = false
    }

    /// Four beside each other where there's room, two where there isn't. An empty one is left out.
    @ViewBuilder private func lists(_ stats: ShareStats) -> some View {
        let lists = [Ranked(title: "Where", rows: stats.where, isPlace: true), Ranked(title: "Came from", rows: stats.came),
                     Ranked(title: "Opened on", rows: stats.device), Ranked(title: "Most downloaded", rows: stats.files)]
            .filter { !$0.rows.isEmpty }
        if !lists.isEmpty {
            let gap = 20.0
            let room = width >= 4 * narrowest + 3 * gap ? 4 : width >= 2 * narrowest + gap || width == 0 ? 2 : 1
            let columns = Array(repeating: GridItem(.flexible(), spacing: gap, alignment: .topLeading), count: min(room, lists.count))
            LazyVGrid(columns: columns, alignment: .leading, spacing: 16) {
                ForEach(lists, id: \.title) { list in
                    VStack(alignment: .leading, spacing: 5) {
                        small(list.title).accessibilityAddTraits(.isHeader)
                        ForEach(Array(list.rows.enumerated()), id: \.offset) { _, row in
                            HStack(spacing: 8) {
                                Text(LinkWords.name(row, isPlace: list.isPlace)).foregroundStyle(Theme.ink)
                                    .lineLimit(1).truncationMode(.middle)
                                Spacer(minLength: 0)
                                Text(row.n.formatted()).foregroundStyle(Theme.muted).monospacedDigit()
                            }
                            .font(.footnote)
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
            }
        }
    }
}

/// The two settings below the list. Each is saved at once.
struct LinkSettings: View {
    var values: [String: J]
    var save: (String, J) async -> Void
    /// Looking cities up online was chosen, and is still to be confirmed.
    @State private var asks = false
    @State private var saving = false

    static let warning = "This sends the internet address of everyone who opens a link to ipwho.is, a lookup service outside your network. "
        + "Nothing else is sent: no file names, no link, nothing about you."

    private var online: Bool { values["share_place"]?.text == "online" }

    var body: some View {
        Section {
            place
            if online { SettingsWarning(text: Self.warning + " Switch back to Country and it stops at once.") }
            kept
        }
    }

    private var place: some View {
        let words = words("Where visitors are", online ? "The city, from ipwho.is, a lookup service on the internet."
                          : "The country, from a list inside Nasby. Nothing leaves your network.")
        let choice = Picker("Where visitors are", selection: Binding(get: { online || asks }, set: { choose($0) })) {
            Text("Country").tag(false)
            Text("City, looked up online").tag(true)
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .disabled(saving)
        return ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) {
                words.frame(minWidth: 240, idealWidth: 240, maxWidth: .infinity, alignment: .leading)
                choice.fixedSize()
            }
            VStack(alignment: .leading, spacing: 8) {
                words
                choice
            }
        }
        .confirmationDialog("Look cities up online?", isPresented: $asks, titleVisibility: .visible) {
            Button("Look up online") { store("share_place", .s("online")) }
        } message: {
            Text(Self.warning)
        }
    }

    private var kept: some View {
        let days = values["share_visit_days"].map { Int($0.number) } ?? 90
        return HStack(spacing: 12) {
            words("Keep visitor details", "Addresses are stored shortened. The totals stay after the details are gone.")
                .frame(maxWidth: .infinity, alignment: .leading)
            Picker("Keep visitor details", selection: Binding(get: { days }, set: { store("share_visit_days", .i($0)) })) {
                // The web may hold another number than these
                ForEach(Set([30, 90, 180, 365, days]).sorted(), id: \.self) { Text($0 == 1 ? "1 day" : "\($0) days").tag($0) }
            }
            .pickerStyle(.menu)
            .labelsHidden()
            .fixedSize()
            .disabled(saving)
        }
    }

    private func words(_ title: String, _ detail: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).foregroundStyle(Theme.ink)
            Text(detail).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func choose(_ wantsOnline: Bool) {
        if !wantsOnline {
            asks = false
            if online { store("share_place", .s("list")) }
        } else if !online {
            asks = true
        }
    }

    private func store(_ key: String, _ value: J) {
        saving = true
        Task {
            await save(key, value)
            saving = false
        }
    }
}
