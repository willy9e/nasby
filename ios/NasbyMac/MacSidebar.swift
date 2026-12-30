import SwiftUI

/// What's open beside the sidebar: a page, one an add-on brings, or a saved search.
enum SidePlace: Hashable {
    case home, search
    /// Photos, on its videos.
    case videos
    case page(Page)
    case addon(route: String, title: String)
    case saved(SavedSearch)

    /// What its pages are kept under while another is open.
    var key: String {
        switch self {
        case .home: "home"
        case .search: "search"
        case .videos: "videos"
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
        case "videos": self = .videos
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
    @FocusState private var isWalked: Bool
    /// The pages this account hid are shown as well.
    @State private var showsHidden = false

    var body: some View {
        let plan = MenuPlan(session)
        let parts = Self.parts(plan, session, added: menu.asked, showsHidden: showsHidden)
        let hidden = MenuItem.offered(on: session.config, added: menu.asked).count(where: plan.isHidden)
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                Mark(size: 26)
                Text("Nasby").font(.system(size: 16, weight: .bold))
            }
            .padding(.horizontal, 10).padding(.top, 2).padding(.bottom, 14)
            .accessibilityElement(children: .combine)
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if savedGo == .top { saved }
                    ForEach(parts) { part in
                        if let group = part.heading {
                            // As on the web, a folded heading's pages are there all the same while one of them is open
                            let shut = plan.folded.contains(group.saved) && !part.rows.contains { $0.holds(open) }
                            heading(group, shut: shut) { session.choose(plan.folding(group, !plan.folded.contains(group.saved)).changes(from: plan)) }
                            if !shut { ForEach(part.rows) { item($0) } }
                        } else {
                            if part.group == .system { MacWeb.navLine.frame(height: 1).padding(.top, 14).padding(.bottom, 10) }
                            ForEach(part.rows) { item($0) }
                        }
                    }
                    if savedGo == .show { saved }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // Up and down walk the rows, once one has been clicked
            .focusable()
            .focused($isWalked)
            .focusEffectDisabled()
            .onMoveCommand { way in
                guard way == .up || way == .down,
                      let next = MacNav.walk(parts, from: open, folded: plan.folded, by: way == .down ? 1 : -1) else { return }
                go(next)
            }
            MacSideFoot(go: go).padding(.top, 16)
        }
        .padding(.horizontal, 12)
        .padding(.bottom, 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .contentShape(Rectangle())
        .contextMenu {
            if hidden > 0 {
                Button(showsHidden ? "Hide them again" : "Show \(Upkeep.count(hidden, "hidden page", "hidden pages"))") { showsHidden.toggle() }
            }
            Button("Arrange the sidebar…") { MacSettingsPlace.shared.ask(.personalize, then: .options("menu")) }
        }
        .foregroundStyle(MacWeb.navInk)
        .background(MacWeb.nav.ignoresSafeArea())
        // Dark in light mode too, as the web's menu is
        .environment(\.colorScheme, .dark)
        // The web app's bar has no button for this: the View menu has it
        .toolbar(removing: .sidebarToggle)
    }

    /// The rows the sidebar lists, under their headings.
    static func parts(_ plan: MenuPlan, _ session: Session, added: [WebPages.Entry]?, showsHidden: Bool = false) -> [MacNav.Part] {
        MacNav.parts(plan, on: session.config, added: added, merged: { session.option($0) }, showsHidden: showsHidden)
    }

    private func row(_ place: SidePlace, _ title: String, icon: String?, or symbol: String, count: Int = 0, lit: Bool? = nil) -> some View {
        let isOn = lit ?? (place == open)
        return Button {
            isWalked = true
            go(place)
        } label: {
            HStack(spacing: 12) {
                WebIcon(name: icon, otherwise: symbol)
                Text(title).font(.system(size: 13.5, weight: isOn ? .medium : .regular)).lineLimit(1)
                Spacer(minLength: 0)
                if count > 0 {
                    Text(count.formatted(.number.grouping(.never))).font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(Theme.shared.accentInk)
                        .padding(.horizontal, 8).padding(.vertical, 1)
                        .background(Theme.shared.fill, in: Capsule())
                }
            }
            .foregroundStyle(isOn ? MacWeb.navInk : MacWeb.navMuted)
            .padding(.horizontal, 12)
            .frame(height: 36)
            .background(isOn ? MacWeb.navSoft : .clear, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isOn ? .isSelected : [])
        .accessibilityIdentifier("side-\(place.key)")
    }

    private func heading(_ group: Page.Group, shut: Bool, fold: @escaping () -> Void) -> some View {
        Button(action: fold) {
            HStack {
                Text(group.title).font(.system(size: 12.5, weight: .medium))
                Spacer(minLength: 0)
                Image(systemName: "arrowtriangle.down.fill").font(.system(size: 6)).rotationEffect(.degrees(shut ? -90 : 0))
            }
            .foregroundStyle(MacWeb.navMuted.opacity(0.75))
            .padding(.horizontal, 12).padding(.top, 14).padding(.bottom, 5)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(.isHeader)
        .accessibilityValue(shut ? "Folded" : "Open")
        .accessibilityIdentifier("side-heading-\(group.rawValue)")
    }

    /// A page's row, and under the open one the pages that share it.
    @ViewBuilder private func item(_ one: MacNav.Row) -> some View {
        let isLit = one.holds(open)
        let count: Int = if case .page(let page) = one.place { MenuCounts.shared.count(page, in: session) } else { 0 }
        row(one.place, one.title, icon: one.icon, or: one.symbol, count: count, lit: isLit)
            .modifier(MacDropTarget(send: one.name == "browse" && session.placeToAdd(session.config?.inbox ?? "your NAS") != nil
                                    ? { MacDrop.send($0, to: session.ownPlaceToAdd, with: session) } : nil, corner: 12))
        if isLit, !one.subs.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(one.subs, id: \.place) { sub in
                    Button {
                        isWalked = true
                        go(sub.place)
                    } label: {
                        Text(sub.title).font(.system(size: 13.5, weight: sub.place == open ? .medium : .regular))
                            .foregroundStyle(sub.place == open ? MacWeb.navInk : MacWeb.navMuted)
                            .frame(maxWidth: .infinity, minHeight: 28, alignment: .leading)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(sub.place == open ? .isSelected : [])
                    .accessibilityIdentifier("side-sub-\(sub.place.key)")
                }
            }
            .padding(.leading, 42).padding(.top, 3).padding(.bottom, 8)
        }
    }

    /// An account that's kept to some folders gets none, as on the web; without any there's no heading.
    @ViewBuilder private var saved: some View {
        if session.config?.me.isLimited != true, menu.searches.value?.isEmpty != true {
            Text("Saved searches").font(.system(size: 11.5, weight: .medium)).foregroundStyle(MacWeb.navMuted)
                .padding(.horizontal, 12).padding(.top, 20).padding(.bottom, 6)
                .accessibilityAddTraits(.isHeader)
            switch menu.searches {
            case .waiting:
                ProgressView().controlSize(.small).padding(.horizontal, 12).accessibilityLabel("Loading")
            case .here(let all):
                ForEach(all) { search in
                    row(.saved(search), search.name, icon: search.watch ? "bell" : "star", or: search.watch ? "bell.fill" : "star")
                        .savedSearchActions(search, in: menu)
                }
            case .failed(let words):
                Button(session.away ? "Not answering. Try again" : "\(words) Try again") { Task { await menu.loadSearches(session) } }
                    .buttonStyle(.plain)
                    .font(.system(size: 12.5)).foregroundStyle(MacWeb.navMuted)
                    .padding(.horizontal, 12)
            }
        }
    }
}
