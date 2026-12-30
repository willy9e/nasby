import SwiftUI

// What the Menu page and the Mac's sidebar both show besides the app's own pages: the searches that were saved and
// the pages of an add-on newer than this app.

extension MenuItem {
    /// All that's in this account's menu, with what the NAS said of its add-ons' pages.
    static func offered(on config: ServerConfig?, added: [WebPages.Entry]?) -> [MenuItem] {
        all(for: config, added: added ?? WebPages.entries(on: config)).filter { config?.isLockedOff($0.name) != true }
    }
}

extension MenuPlan {
    /// The same with a heading folded or opened.
    func folding(_ group: Page.Group, _ isFolded: Bool) -> MenuPlan {
        var new = self
        new.folded.removeAll { $0 == group.saved }
        if isFolded { new.folded.append(group.saved) }
        return new
    }
}

@MainActor @Observable
final class SideMenu {
    var searches: Loaded<[SavedSearch]> = .waiting
    /// The add-ons' pages as the NAS gave them, for an add-on this app has no list for.
    var asked: [WebPages.Entry]?
    /// The saved searches something is being done with.
    var busy: Set<Int> = []
    var removing: SavedSearch?
    var said: Said?
    var problem: String?
    @ObservationIgnored private var round = Round()

    /// The counts, the saved searches, and the pages of an add-on newer than this app. The list of
    /// pages is there without them, so an answer that doesn't come takes nothing off it.
    func load(_ session: Session) async {
        guard session.config?.me.isLimited != true, let client = session.client else { return }
        async let counted: Void = MenuCounts.shared.refresh(for: session)
        async let looked: Void = loadSearches(session)
        let on = session.config?.addons ?? []
        if on.allSatisfy({ WebPages.known[$0.id] != nil }) {
            asked = nil
        } else if let all = try? await client.addonPages() {
            asked = all.flatMap(\.entries)
        }
        _ = await (counted, looked)
    }

    func loadSearches(_ session: Session) async {
        guard session.option("menu.saved") != MenuView.SavedGo.hide, session.config?.me.isLimited != true else { return }
        await session.load(Binding { self.searches } set: { self.searches = $0 }, round: Binding { self.round } set: { self.round = $0 }) {
            try await $0.savedSearches()
        }
    }

    func watch(_ search: SavedSearch, _ session: Session) {
        change(search, session) { self.said = try await $0.ring(search, as: session.config?.me) }
    }

    func remove(_ search: SavedSearch, _ session: Session) {
        change(search, session) { try await $0.deleteSaved(search.id) }
    }

    /// Does something with a saved search, and has the list say how it is then.
    private func change(_ search: SavedSearch, _ session: Session, _ work: @escaping (NasbyClient) async throws -> Void) {
        guard busy.insert(search.id).inserted else { return }
        Task {
            if let wrong = await session.attempt(work) { problem = wrong }
            await loadSearches(session)
            busy.remove(search.id)
        }
    }
}

/// What a saved search offers when it's held down or right-clicked, and the question before it goes.
private struct SavedSearchActions: ViewModifier {
    var search: SavedSearch
    var menu: SideMenu
    @Environment(Session.self) private var session

    func body(content: Content) -> some View {
        @Bindable var menu = menu
        let may = session.mayEverywhere(.organize), alerts = may && search.canAlert
        content
            .accessibilityActions { if alerts { Button(search.bell.words) { menu.watch(search, session) } } }
            .contextMenu {
                if may {
                    if alerts { Button(search.bell.words, systemImage: search.bell.icon) { menu.watch(search, session) } }
                    Button("Delete", systemImage: "trash", role: .destructive) { menu.removing = search }.tint(.red)
                }
            }
            .confirmationDialog("Delete this saved search?", isPresented: $menu.removing.isAbout(search), titleVisibility: .visible) {
                Button("Delete", role: .destructive) { menu.remove(search, session) }
            } message: {
                Text("“\(search.name)” goes for everyone on this Nasby. The files stay.")
            }
    }
}

extension View {
    func savedSearchActions(_ search: SavedSearch, in menu: SideMenu) -> some View { modifier(SavedSearchActions(search: search, menu: menu)) }
}
