import SwiftUI

/// Every page of the NAS that has no tab here, in the order and under the headings this account chose
/// (`MenuOptionsView`), and the searches that were saved: the web app's side menu, as a page. It opens
/// from the top of Home, and can be a tab itself.
struct MenuView: View {
    @Environment(Session.self) private var session
    @State private var counts = MenuCounts.shared
    /// The saved searches, and the pages of an add-on newer than this app.
    @State private var beside = SideMenu()
    /// The pages this account hid are shown as well.
    @State private var showsHidden = false
    @AccountOption("menu.saved") private var savedGo: SavedGo
    /// Where the saved searches go, by the web app's names for it.
    enum SavedGo: String, OptionValue { case show, top, hide }

    /// An account that's kept to some folders gets neither the counts nor the saved searches.
    private var isLimited: Bool { session.config?.me.isLimited == true }

    var body: some View {
        let config = session.config
        let plan = MenuPlan(session)
        let all = MenuItem.offered(on: config, added: beside.asked).filter { $0.page.map(Prefs.shared.isTab) != true }
        let hidden = all.count(where: plan.isHidden)
        CardList(most: 3, flows: true) {
            if savedGo == .top { saved }
            ForEach(plan.parts(showsHidden ? all : all.filter { !plan.isHidden($0) })) { part($0, of: plan) }
            if hidden > 0 {
                Section {
                    Button { withAnimation { showsHidden.toggle() } } label: {
                        SettingsLabel(title: showsHidden ? "Hide them again" : "Show \(Upkeep.count(hidden, "hidden page", "hidden pages"))",
                                      icon: showsHidden ? "eye.slash" : "eye")
                    }
                    .accessibilityIdentifier("menu-hidden")
                } footer: {
                    Text("Hidden in the menu's options, here or in the web app.")
                }
            }
            if savedGo == .show { saved }
            Section {
                NavigationLink(value: Route.settings) { SettingsLabel(title: Page.settings.title, icon: Page.settings.icon) }
                    .accessibilityIdentifier("menu-settings")
            }
        }
        .navigationTitle(Page.menu.title)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                NavigationLink(value: Route.options("menu")) { Label("Menu options", systemImage: "slider.horizontal.3") }
                    .accessibilityIdentifier("menuArrange")
            }
        }
        .pulledDown(itself: true) {
            // How it's arranged comes with what the NAS knows about the account
            await session.refreshConfig()
            await load()
        }
        .catchesUp(load)
        // Again when the saved searches are shown after all
        .task(id: savedGo == .hide) { await load() }
        .problem($beside.problem)
        .said($beside.said)
    }

    // ---------------------------------------------------------------- the pages

    @ViewBuilder private func part(_ part: MenuPlan.Part, of plan: MenuPlan) -> some View {
        if let group = part.heading {
            let isFolded = plan.folded.contains(group.saved)
            Section {
                if !isFolded { ForEach(part.items) { row($0) } }
            } header: {
                heading(group, isFolded: isFolded) {
                    withAnimation { session.choose(plan.folding(group, !isFolded).changes(from: plan)) }
                }
            }
        } else {
            Section { ForEach(part.items) { row($0) } }
        }
    }

    /// A heading, which folds what's under it away, as on the web.
    private func heading(_ group: Page.Group, isFolded: Bool, fold: @escaping () -> Void) -> some View {
        Button(action: fold) {
            HStack(spacing: 8) {
                Text(group.title).multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                Image(systemName: "chevron.down").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                    .rotationEffect(.degrees(isFolded ? -90 : 0))
                    .accessibilityHidden(true)
            }
            .padding(.vertical, 13)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.vertical, -13)
        .accessibilityAddTraits(.isHeader)
        .accessibilityValue(isFolded ? "Folded" : "Open")
        .accessibilityHint(isFolded ? "Shows its pages" : "Folds its pages away")
        .accessibilityIdentifier("menuGroup-\(group.rawValue)")
    }

    private func row(_ item: MenuItem) -> some View {
        let count = item.page.map { counts.count($0, in: session) } ?? 0
        return NavigationLink(value: item.route) {
            HStack(spacing: 8) {
                SettingsLabel(title: item.title, icon: item.icon)
                Spacer(minLength: 0)
                if count > 0 { Text(count.formatted()).monospacedDigit().foregroundStyle(Theme.muted) }
            }
        }
        .accessibilityIdentifier(item.page.map { "menu-\($0.rawValue)" } ?? "menu-addon-\(item.name)")
    }

    /// The number the web's menu puts beside a page: what waits in Review, and what's coming up, as
    /// this account chose in the menu's options.
    nonisolated static func count(_ page: Page, _ stats: Stats?, _ ui: [String: PrefValue]?) -> Int {
        guard let stats else { return 0 }
        switch page {
        case .review:
            if case .flag(false) = ui?["menu.badge_review"] { return 0 }
            var least = 0
            if case .number(let n) = ui?["menu.badge_review_min"] { least = Int(n) }
            return stats.pending >= least ? stats.pending : 0
        case .due:
            var within = "month"
            if case .text(let chosen) = ui?["menu.badge_due"] { within = chosen }
            return stats.dueCounts?[within] ?? 0
        default: return 0
        }
    }

    // ---------------------------------------------------------------- the saved searches

    @ViewBuilder private var saved: some View {
        // Without any, nothing: as on the web
        if !isLimited, beside.searches.value?.isEmpty != true {
            Section("Saved searches") {
                switch beside.searches {
                case .waiting:
                    ProgressView().frame(maxWidth: .infinity).accessibilityLabel("Loading")
                case .here(let all):
                    ForEach(all) { row($0) }
                case .failed(let words):
                    VStack(alignment: .leading, spacing: 8) {
                        Text(session.away ? "Your Nasby isn't answering. They show here when it's back." : words)
                            .font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                        TextButton("Try again") { Task { await beside.loadSearches(session) } }
                    }
                    .whenBack { Task { await beside.loadSearches(session) } }
                }
            }
        }
    }

    private func row(_ search: SavedSearch) -> some View {
        let alerts = session.mayEverywhere(.organize) && search.canAlert
        return NavigationLink(value: Route.asking(search.search, name: search.name)) {
            HStack(spacing: 8) {
                SettingsLabel(title: search.name, icon: "star")
                Spacer(minLength: 0)
                if alerts { bell(search) }
            }
        }
        .accessibilityValue(search.watch ? "Alerts on for new matches" : "")
        .accessibilityIdentifier("menuSearch-\(search.id)")
        .swipeActions {
            // Not the destructive role: the list would take the row away before the answer
            if session.mayEverywhere(.organize) { Button("Delete", systemImage: "trash") { beside.removing = search }.tint(Theme.critical) }
        }
        .savedSearchActions(search, in: beside)
    }

    /// The web's bell. With VoiceOver it's one of the row's actions.
    private func bell(_ search: SavedSearch) -> some View {
        Button { beside.watch(search, session) } label: {
            ZStack {
                if beside.busy.contains(search.id) {
                    ProgressView().controlSize(.small)
                } else {
                    Image(systemName: search.watch ? "bell.fill" : "bell").foregroundStyle(search.watch ? Theme.shared.accent : Theme.muted)
                }
            }
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.borderless)
        .padding(.vertical, -11)
        .accessibilityHidden(true)
    }

    // ---------------------------------------------------------------- loading

    private func load() async { await beside.load(session) }
}

/// What waits in Review and what's coming up, as the NAS last counted them, for the Menu and for those
/// pages' tabs.
@MainActor @Observable
final class MenuCounts {
    static let shared = MenuCounts()

    private var stats: Stats?
    /// Whose they are: another account that signs in here isn't shown them.
    @ObservationIgnored private weak var client: NasbyClient?

    /// The number beside a page, as this account wants it. 0 is none.
    func count(_ page: Page, in session: Session) -> Int {
        guard let stats, client === session.client else { return 0 }
        return MenuView.count(page, stats, session.config?.ui)
    }

    /// Counts again. When there's no answer they stay as they were.
    func refresh(for session: Session) async {
        guard session.phase == .signedIn, session.config?.me.isLimited != true, let client = session.client else { return }
        do {
            let new = try await client.stats()
            guard client === session.client else { return }
            self.client = client
            stats = new
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch {}
    }

    /// Keeps them fresh for the tab bar, once a minute as the web app does, as long as one of the
    /// tabs has a count.
    func follow(_ session: Session, tabs: [Page]) async {
        while tabs.contains(.review) || tabs.contains(.due), !Task.isCancelled {
            await refresh(for: session)
            try? await Task.sleep(for: .seconds(60))
        }
    }
}
