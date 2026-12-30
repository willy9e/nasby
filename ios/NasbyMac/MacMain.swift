import SwiftUI

/// The signed-in app: the sidebar, and beside it the open page with its own way further in.
struct MainView: View {
    @Environment(Session.self) private var session
    @State private var open = SidePlace.home
    /// Each page's own way further in, kept while another is open.
    @State private var routers = Routers()
    /// What the iPhone's row of tabs tells a page. Here it's only how wide the page is.
    @State private var row = TabRowState()
    @State private var menu = SideMenu()
    @State private var spot = ViewSpot()
    /// Another page than Home has been open since the app came in: something may be picked or typed there.
    @State private var hasLeftHome = false
    /// The pages that have their own field to search in.
    @State private var withField: Set<String> = []
    @AccountOption("menu.saved") private var savedGo: MenuView.SavedGo
    @Environment(\.openSettings) private var openSettings

    private var split: some View {
        NavigationSplitView {
            MacSidebar(open: open, go: go, menu: menu)
                .navigationSplitViewColumnWidth(min: MacWeb.side, ideal: MacWeb.side, max: 300)
        } detail: {
            TabPages(router: routers[open.key]) {
                // Laid over the page, so that they stand after what the page puts in its bar: the account's is the last one
                root.overlay {
                    // Home puts its own beside what's added there; the search page has its field
                    if open != .home, open != .search {
                        Color.clear.allowsHitTesting(false).toolbar { MacTopActions(shell: shell, name: session.config?.me.firstName, searches: !withField.contains(open.key)) }
                    }
                }
            }
                // The web app's bar is the page's own color, with no line under it
                .toolbarBackground(.hidden, for: .windowToolbar)
                .environment(\.macShell, shell)
                .id(open.key)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { measured($0) }
        }
    }

    var body: some View {
        @Bindable var session = session
        // The strips stand under the whole window: a Mac's sidebar and pages are views of their own, which cover what's
        // laid over them
        VStack(spacing: 0) {
            split
            Strips(foot: .infinity, takes: .constant(0))
                .environment(routers[open.key])
        }
        .background(Theme.bg.ignoresSafeArea())
        // What the menu bar can do from any page
        .focusedSceneValue(\.macBack, routers[open.key].path.isEmpty ? nil : MacAction { let pages = routers[open.key]; pages.back(to: pages.path.count - 1) })
        .focusedSceneValue(\.macSearchNAS, MacAction { MacFind.shared.isWanted = true; open = .search; hasLeftHome = true })
        .focusedSceneValue(\.macPlaces, places)
        .focusedSceneValue(\.macPlayPause, MusicPlayer.shared.current == nil ? nil : MacAction { MusicPlayer.shared.toggle() })
        .focusedSceneValue(\.macNext, MusicPlayer.shared.hasNext ? MacAction { MusicPlayer.shared.next() } : nil)
        .focusedSceneValue(\.macPrevious, MusicPlayer.shared.current == nil ? nil : MacAction { MusicPlayer.shared.previous() })
        .environment(row)
        // A Mac has no size classes of its own, and pages that ask have a whole window's room
        .environment(\.horizontalSizeClass, .regular)
        .environment(\.verticalSizeClass, .regular)
        .background { ViewFinder(spot: spot).accessibilityHidden(true) }
        .problem($session.optionTrouble)
        .problem(Bindable(MacDrop.shared).problem)
        .problem($menu.problem)
        .said($menu.said)
        .task { await MenuCounts.shared.follow(session, tabs: [.review, .due]) }
        .task(id: savedGo == .hide) { await menu.load(session) }
        .onChange(of: session.fronts) {
            // What's asked of an owner without a name takes the place of all this: only where nobody has begun anything
            if !hasLeftHome, routers.areAtFirst, !spot.isBusy, session.atWork == 0 { session.askProfile() }
        }
        .onAppear {
            #if DEBUG
            if let tab = TryOut.settings {
                MacSettingsWindow.shared.tab = tab
                openSettings()
            } else if let place = TryOut.place {
                go(place)
                if let folder = TryOut.folder { routers[open.key].push(.folder(folder)) }
                if TryOut.comesBack {
                    Task {
                        try? await Task.sleep(for: .seconds(1.5))
                        go(.home)
                        try? await Task.sleep(for: .seconds(1.5))
                        go(place)
                    }
                }
            }
            #endif
            // "Open the files kept on this Mac", with the NAS not answering: straight to them
            if session.takeOfflineStart() {
                go(.home)
                if !Offline.shared.items.isEmpty { routers["home"].push(.offline) }
            }
        }
    }

    private var shell: MacShell {
        MacShell(hasField: { withField.insert(open.key) },
                 search: { MacFind.shared.isWanted = true; open = .search; hasLeftHome = true },
                 account: { MacSettingsWindow.shared.tab = .account; openSettings() })
    }

    /// The sidebar's pages in its order, for Go and ⌘1 to ⌘9.
    private var places: [MacPlaceAction] {
        let plan = MenuPlan(session)
        let all = MenuItem.offered(on: session.config, added: menu.asked)
        let pages = MacSidebar.parts(plan, of: all).flatMap(\.items).map { (SidePlace($0), $0.title) }
        return ([(.home, "Home"), (.search, "Search")] + pages).map { place, title in
            MacPlaceAction(id: place.key, title: title, go: MacAction { go(place) })
        }
    }

    private func go(_ place: SidePlace) {
        // Settings are a window of their own
        if place == .page(.settings) {
            MacSettingsWindow.shared.tab = .account
            return openSettings()
        }
        // The open page, clicked once more, goes back to its first
        if place == open {
            let pages = routers[place.key]
            return pages.back(to: pages.wayBack)
        }
        open = place
        if place != .home { hasLeftHome = true }
    }

    private func measured(_ width: CGFloat) {
        (Space.shared.isTight, Space.shared.isAcross, Space.shared.width, Space.shared.bar) = (true, true, width, width)
        row.place.bar = width
    }

    @ViewBuilder private var root: some View {
        switch open {
        case .home: HomeView()
        case .search: SearchView()
        case .page(.files): BrowseView(path: "", starts: true)
        case .page(let page): RouteView(route: page.route)
        case .addon(let route, let title): RouteView(route: .web(route: route, title: title))
        case .saved(let search): SearchView(asking: search.search, named: search.name)
        }
    }
}
