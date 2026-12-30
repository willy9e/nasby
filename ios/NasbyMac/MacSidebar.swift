import SwiftUI

/// What's open beside the sidebar: a page, one an add-on brings, or a saved search.
enum SidePlace: Hashable {
    case home, search
    case page(Page)
    case addon(route: String, title: String)
    case saved(SavedSearch)

    /// What its pages are kept under while another is open.
    var key: String {
        switch self {
        case .home: "home"
        case .search: "search"
        case .page(let page): page.rawValue
        case .addon(let route, _): "addon:\(route)"
        case .saved(let search): "search:\(search.id)"
        }
    }

    /// By a page's name, here or in the web app's menu.
    init?(named name: String) {
        switch name {
        case "home": self = .home
        case "search": self = .search
        default:
            guard let page = Page.allCases.first(where: { $0.rawValue == name || $0.menuName == name }) else { return nil }
            self = .page(page)
        }
    }

    init(_ item: MenuItem) {
        switch item {
        case .page(let page): self = .page(page)
        case .addon(let entry): self = .addon(route: entry.route, title: entry.title)
        }
    }
}

/// The account's own menu, in its order and under its headings, where the iPhone has tabs, the Menu and Home's buttons.
struct MacSidebar: View {
    var open: SidePlace
    var go: (SidePlace) -> Void
    var menu: SideMenu
    @Environment(Session.self) private var session
    @AccountOption("menu.saved") private var savedGo: MenuView.SavedGo
    @Environment(\.openSettings) private var openSettings
    /// The pages this account hid are shown as well.
    @State private var showsHidden = false

    var body: some View {
        let plan = MenuPlan(session)
        let all = MenuItem.offered(on: session.config, added: menu.asked)
        let hidden = all.count(where: plan.isHidden)
        List(selection: Binding<SidePlace?>(get: { open }, set: { if let now = $0 { go(now) } })) {
            row(.home, "Home", "house")
            row(.search, "Search", "magnifyingglass")
            if savedGo == .top { saved }
            ForEach(Self.parts(plan, of: all, showsHidden: showsHidden)) { part in
                if let group = part.heading {
                    Section(group.title, isExpanded: Binding(get: { !plan.folded.contains(group.saved) },
                                                             set: { session.choose(plan.folding(group, !$0).changes(from: plan)) })) {
                        ForEach(part.items) { item($0) }
                    }
                } else {
                    Section { ForEach(part.items) { item($0) } }
                }
            }
            if savedGo == .show { saved }
        }
        .listStyle(.sidebar)
        .contextMenu {
            if hidden > 0 {
                Button(showsHidden ? "Hide them again" : "Show \(Upkeep.count(hidden, "hidden page", "hidden pages"))") { showsHidden.toggle() }
            }
            Button("Arrange the sidebar…") { settings(.options) }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { foot }
    }

    /// The pages the sidebar lists, under their headings.
    static func parts(_ plan: MenuPlan, of all: [MenuItem], showsHidden: Bool = false) -> [MenuPlan.Part] {
        plan.parts(showsHidden ? all : all.filter { !plan.isHidden($0) })
    }

    private func settings(_ tab: MacSettingsWindow.Page) {
        MacSettingsWindow.shared.tab = tab
        openSettings()
    }

    private func row(_ place: SidePlace, _ title: String, _ icon: String, count: Int = 0) -> some View {
        Label(title, systemImage: icon)
            .badge(count)
            .tag(place)
            .accessibilityIdentifier("side-\(place.key)")
    }

    private func item(_ item: MenuItem) -> some View {
        row(SidePlace(item), item.title, item.icon, count: item.page.map { MenuCounts.shared.count($0, in: session) } ?? 0)
            .modifier(MacDropTarget(send: item.page == .files && session.placeToAdd(session.config?.inbox ?? "your NAS") != nil
                                    ? { MacDrop.send($0, to: session.ownPlaceToAdd, with: session) } : nil, corner: 6))
    }

    /// An account that's kept to some folders gets none, as on the web; without any there's no heading.
    @ViewBuilder private var saved: some View {
        if session.config?.me.isLimited != true, menu.searches.value?.isEmpty != true {
            Section("Saved searches") {
                switch menu.searches {
                case .waiting:
                    ProgressView().controlSize(.small).accessibilityLabel("Loading")
                case .here(let all):
                    ForEach(all) { search in
                        row(.saved(search), search.name, search.watch ? "bell.fill" : "star")
                            .savedSearchActions(search, in: menu)
                    }
                case .failed(let words):
                    Button(session.away ? "Not answering. Try again" : "\(words) Try again") { Task { await menu.loadSearches(session) } }
                        .foregroundStyle(Theme.muted)
                }
            }
        }
    }

    /// Who's signed in, and on which NAS. It opens Settings.
    private var foot: some View {
        Button { settings(.account) } label: {
            HStack(spacing: 8) {
                Image(systemName: "gearshape").foregroundStyle(Theme.muted)
                VStack(alignment: .leading, spacing: 1) {
                    if let name = session.config?.me.firstName { Text(name).lineLimit(1) }
                    Text(session.shortAddress).font(.caption).foregroundStyle(Theme.muted).lineLimit(1).truncationMode(.middle)
                }
                Spacer(minLength: 0)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .accessibilityLabel("Settings")
        .accessibilityIdentifier("side-settings")
    }
}
