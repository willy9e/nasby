import SwiftUI

// Settings, as a page of the main window laid out as the web app's (settings.ts): its own list of parts at the
// left, and beside it a box to find a setting, the part's name, and its cards.

/// A part of Settings.
enum MacSettingsSpot: Hashable {
    case personalize, notifications, account, addons
    /// One of the NAS's pages, by the web app's name for it.
    case group(String)

    /// What its pages are kept under while another is open.
    var key: String {
        switch self {
        case .personalize: "settings:personalize"
        case .notifications: "settings:notifications"
        case .account: "settings:account"
        case .addons: "settings:addons"
        case .group(let id): "settings:\(id)"
        }
    }

    /// By the word `-settings` is given, which also takes the four the Settings window had.
    init(named name: String) {
        switch name {
        case "personalize", "general", "options": self = .personalize
        case "notifications", "alerts": self = .notifications
        case "account": self = .account
        case "addons": self = .addons
        case "nas": self = .group("drives")
        default: self = .group(name)
        }
    }
}

/// Which part of Settings is chosen, and what asks for Settings from outside the page.
@MainActor @Observable
final class MacSettingsPlace {
    static let shared = MacSettingsPlace()
    var spot = MacSettingsSpot.account
    /// Goes up each time Settings is asked for.
    private(set) var asks = 0
    @ObservationIgnored private var isAsked = false
    @ObservationIgnored private var route: Route?
    /// Asked for before anyone is signed in: what's kept on this Mac is in a sheet then.
    var isOut = false

    /// To Settings, at a part, and there to a page of it.
    func ask(_ spot: MacSettingsSpot? = nil, then route: Route? = nil) {
        if let spot { self.spot = spot }
        (self.route, isAsked) = (route, true)
        asks += 1
    }

    func take() -> Bool {
        defer { isAsked = false }
        return isAsked
    }

    func further() -> Route? {
        defer { route = nil }
        return route
    }
}

/// Where a page leads to Settings: they open, and the page it led from is there again.
struct MacSettingsLink: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        Theme.bg.ignoresSafeArea().onAppear {
            dismiss()
            MacSettingsPlace.shared.ask(.account)
        }
    }
}

struct MacSettingsPage: View {
    var routers: Routers
    @Environment(Session.self) private var session
    @Bindable private var place = MacSettingsPlace.shared
    @State private var query = ""
    @State private var width: CGFloat = 900
    @AccountOption("menu.badge_review") private var countsReview: Bool

    /// A heading of the list and what's under it.
    struct Heading: Equatable {
        var title: String
        var rows: [Row]
    }

    struct Row: Equatable {
        var spot: MacSettingsSpot
        var title: String
    }

    /// The list for whoever is signed in. The NAS's pages are there for whoever runs it, and nobody else is told of them.
    nonisolated static func list(for me: Me?, sendsToDevices: Bool = false) -> [Heading] {
        var list = [Heading(title: "You", rows: [Row(spot: .personalize, title: "Personalize"), Row(spot: .account, title: "Your account")])]
        // As NotificationsView.isOffered says
        if sendsToDevices || me?.runsIt == true { list[0].rows.insert(Row(spot: .notifications, title: "Notifications"), at: 1) }
        guard me?.runsIt == true else { return list }
        let shown = SettingGroup.shown(to: me)
        for heading in SettingGroup.Heading.allCases {
            var rows = shown.filter { $0.heading == heading }.map { Row(spot: .group($0.id), title: $0.title) }
            if heading == .system { rows.append(Row(spot: .addons, title: "Manage add-ons")) }
            if !rows.isEmpty { list.append(Heading(title: heading.rawValue, rows: rows)) }
        }
        return list
    }

    private var list: [Heading] { Self.list(for: session.config?.me, sendsToDevices: session.config?.push == true) }

    /// A part nobody gave this account is their own instead.
    private var spot: MacSettingsSpot {
        list.flatMap(\.rows).contains { $0.spot == place.spot } ? place.spot : .account
    }

    var body: some View {
        // The web app's list lies across the top where the page is narrow
        let isNarrow = width < 620
        let layout = isNarrow ? AnyLayout(VStackLayout(alignment: .leading, spacing: 10)) : AnyLayout(HStackLayout(alignment: .top, spacing: 32))
        layout {
            if isNarrow { across } else { beside }
            VStack(alignment: .leading, spacing: 0) {
                find
                if query.trimmingCharacters(in: .whitespaces).isEmpty { chosen } else { found }
            }
        }
        .padding(.leading, MacWeb.edge).padding(.trailing, 8).padding(.top, 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Theme.bg.ignoresSafeArea())
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
        .navigationTitle("Settings")
    }

    private var beside: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 2) {
                Text("Settings").font(.system(size: 12.5, weight: .medium)).foregroundStyle(Theme.muted)
                    .padding(.horizontal, 10).padding(.bottom, 8)
                ForEach(Array(list.enumerated()), id: \.offset) { n, heading in
                    if n > 0 { Theme.line.frame(height: 1).padding(.top, 12) }
                    Text(heading.title).font(.system(size: 16, weight: .bold)).foregroundStyle(Theme.ink)
                        .padding(.horizontal, 12).padding(.top, n > 0 ? 14 : 2).padding(.bottom, 6)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(heading.rows, id: \.spot) { row($0, indent: 24) }
                }
                if let version = session.config?.version, !version.isEmpty {
                    Text("Nasby v\(version)").font(.system(size: 12.5)).foregroundStyle(Theme.muted).padding(.horizontal, 10).padding(.top, 14)
                }
            }
            .padding(.bottom, 16)
        }
        .frame(width: 190)
    }

    private var across: some View {
        ScrollViewReader { bar in
            ScrollView(.horizontal) {
                HStack(spacing: 4) {
                    ForEach(list.flatMap(\.rows), id: \.spot) { row($0, indent: 14).id($0.spot) }
                }
                .fixedSize()
            }
            .scrollIndicators(.never)
            // The chosen one is in sight
            .onChange(of: spot, initial: true) { _, now in bar.scrollTo(now, anchor: .center) }
        }
    }

    private func row(_ row: Row, indent: CGFloat) -> some View {
        let isOn = row.spot == spot
        return Button {
            query = ""
            // Chosen once more, it goes back to its first page
            if isOn { routers[row.spot.key].back(to: 0) }
            place.spot = row.spot
        } label: {
            Text(row.title).font(.system(size: 14, weight: isOn ? .semibold : .regular)).lineLimit(1)
                .foregroundStyle(isOn ? Theme.shared.accent : Theme.ink.opacity(0.78))
                .padding(.leading, indent).padding(.trailing, 14).frame(height: 33)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(isOn ? Theme.shared.soft : .clear, in: Capsule())
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isOn ? .isSelected : [])
        .accessibilityIdentifier("settings-\(row.spot.key)")
    }

    private var find: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").foregroundStyle(Theme.muted).accessibilityHidden(true)
            TextField("Find a setting", text: $query).textFieldStyle(.plain).autocorrectionDisabled()
                .accessibilityLabel("Find a setting")
                .accessibilityIdentifier("settingsFind")
            if !query.isEmpty {
                Button("Clear", systemImage: "xmark.circle.fill") { query = "" }
                    .buttonStyle(.plain).labelStyle(.iconOnly).foregroundStyle(Theme.muted)
            }
        }
        .padding(.horizontal, 14).frame(height: 36)
        .background(Theme.card, in: Capsule())
        .overlay(Capsule().strokeBorder(Theme.line))
        .frame(maxWidth: 420)
        .padding(.bottom, 14)
    }

    /// The chosen part, with its own way further in.
    private var chosen: some View {
        let spot = spot
        return TabPages(router: pages(spot.key)) {
            VStack(alignment: .leading, spacing: 0) {
                Text(title(of: spot)).font(.system(size: 22, weight: .bold)).foregroundStyle(Theme.ink)
                    .accessibilityAddTraits(.isHeader)
                content(spot)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .background(Theme.bg)
            // The heading says which part it is, and the web app's bar has no name in it
            .toolbar(removing: .title)
            .modifier(MacTopBar(isOn: true, pushes: true))
        }
        .environment(\.settingsCards, true)
        .id(spot)
    }

    /// A part's stack, with the search field and the account's button on its pages.
    private func pages(_ key: String) -> Router {
        let pages = routers[key]
        pages.hasTopBar = true
        return pages
    }

    private func title(of spot: MacSettingsSpot) -> String {
        list.flatMap(\.rows).first { $0.spot == spot }?.title ?? "Settings"
    }

    @ViewBuilder private func content(_ spot: MacSettingsSpot) -> some View {
        switch spot {
        case .personalize: SettingsView(part: .personalize)
        case .notifications: NotificationsView()
        case .account: SettingsView(part: .account)
        case .addons: AddonsView()
        case .group(let id): SettingPageView(name: id)
        }
    }

    private var found: some View {
        TabPages(router: pages("settings:found")) {
            CardList { SettingHits(query: query, countsReview: countsReview) }
                .background(Theme.bg)
                .modifier(MacTopBar(isOn: true))
        }
        .environment(\.settingsCards, true)
    }
}

// ---------------------------------------------------------------- the web app's cards

extension EnvironmentValues {
    /// Lists and forms are the web app's cards, one under the other: a page of Settings.
    @Entry var settingsCards = false
}

/// A list's sections as the web app's cards: the heading inside, a line between the rows, and under the card what's
/// said about it.
struct MacCards<Content: View>: View {
    var content: Content

    var body: some View {
        Group(sections: content) { sections in
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    ForEach(sections) { card($0) }
                }
                .frame(maxWidth: 760, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.top, 14).padding(.bottom, 32).padding(.trailing, MacWeb.edge - 8)
            }
        }
        .toggleStyle(SpreadSwitch())
        .labeledContentStyle(SpreadRow())
        .buttonStyle(CardRowButton())
        .textFieldStyle(.roundedBorder)
        .font(.system(size: 14))
    }

    private func card(_ section: SectionConfiguration) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if !section.content.isEmpty {
                VStack(alignment: .leading, spacing: 0) {
                    if !section.header.isEmpty {
                        section.header.font(.system(size: 16, weight: .semibold)).foregroundStyle(Theme.ink)
                            .padding(.top, 8).padding(.bottom, 4)
                    }
                    ForEach(section.content) { row in
                        row.frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 10)
                        if row.id != section.content.last?.id { Theme.line.frame(height: 1) }
                    }
                }
                .padding(.horizontal, 22).padding(.vertical, 8)
                .background(Theme.card, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(Theme.line))
            }
            if !section.footer.isEmpty {
                VStack(alignment: .leading) { section.footer }
                    .font(.system(size: 12.5)).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 6)
            }
        }
    }
}

/// A switch at the far side of its row.
private struct SpreadSwitch: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 12) {
            configuration.label
            Spacer(minLength: 0)
            Toggle(isOn: configuration.$isOn) { configuration.label }.toggleStyle(.switch).labelsHidden()
        }
    }
}

private struct SpreadRow: LabeledContentStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 12) {
            configuration.label
            Spacer(minLength: 0)
            configuration.content
        }
    }
}

/// A row that's pressed: the whole of it. Bare words are the accent's, so that they're seen to be a button.
private struct CardRowButton: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .foregroundStyle(configuration.role == .destructive ? Theme.warn : Theme.shared.accent)
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
            .opacity(!isEnabled ? 0.45 : configuration.isPressed ? 0.6 : 1)
    }
}
