import SwiftUI

// What the iPhone's row of tabs is to its pages, on a Mac: there's none, the sidebar stands in for it.
// The pages ask the same of it, and here there's next to nothing to answer.

enum TabFoot {
    /// Where the row would stand, and what it would take of a page.
    struct Place: Equatable {
        var room: CGFloat = 0
        var beside = EdgeInsets()
        var bar: CGFloat = 0
    }
}

@MainActor @Observable
final class TabRowState {
    var place = TabFoot.Place()
    private var keepers: Set<UUID> = []
    var isHidden: Bool { true }
    var hidesBack: Bool { !keepers.isEmpty }
    var takesBack: Bool { false }

    func hide(_ hides: Bool, for page: UUID) {}

    func hideBack(_ hides: Bool, for page: UUID) {
        if hides { keepers.insert(page) } else { keepers.remove(page) }
    }
}

extension EnvironmentValues {
    /// The row of tabs at the foot of the pages: always nil here.
    @Entry var tabRow: TabFoot.Place?
}

/// A page's word that there's no going back from it for now.
private struct HidesBack: ViewModifier {
    var hides: Bool
    @Environment(TabRowState.self) private var row: TabRowState?
    @State private var id = UUID()
    @State private var isHere = false

    func body(content: Content) -> some View {
        content
            .navigationBarBackButtonHidden(hides)
            .onAppear {
                isHere = true
                row?.hideBack(hides, for: id)
            }
            .onChange(of: hides) { _, now in if isHere { row?.hideBack(now, for: id) } }
            .onDisappear {
                isHere = false
                row?.hideBack(false, for: id)
            }
    }
}

extension View {
    func hidesTabRow(_ hides: Bool) -> some View { self }
    func hidesBack(_ hides: Bool) -> some View { modifier(HidesBack(hides: hides)) }
    func placesBack() -> some View { self }
    func barMakesWay() -> some View { self }
    func barsAcross() -> some View { self }
    func sheetAcross(isWhole: Bool = true) -> some View { self }
}

/// The system's own circle serves where a list is pulled down, which a Mac's seldom is.
struct PullFinder: View {
    var body: some View { EmptyView() }
}
