import SwiftUI

/// A page's bar in a window: the window shows the page's name, so the bar has only what stands beside it, and the
/// field to search is the window's own.
struct PageBar<Head: View>: ViewModifier {
    var search: BarSearch?
    /// The page has something else in its bar for now, like the count of what's selected.
    var isOff: Bool
    var roomy: CGFloat
    /// The head says what page it is: the window's own name would say it twice.
    var namesItself = false
    /// What comes after the head is followed by the room that's free, not led by it.
    var buttonsFollow = true
    @ViewBuilder var head: Head
    @Environment(Session.self) private var session: Session?
    @Environment(Router.self) private var router: Router?

    func body(content: Content) -> some View {
        content
            .toolbar {
                if !isOff, Head.self != EmptyView.self {
                    // A window's bar stands outside the page, and doesn't hand on what the page was told
                    // What says which page it is stands where the name would; what's chosen about a page stands with its buttons
                    ToolbarItem(placement: namesItself ? .navigation : .automatic) { head.environment(session).environment(router) }.bare()
                }
                // Without the window's own name nothing keeps the buttons at the right of the bar
                if namesItself, !isOff, buttonsFollow { pushApart() }
            }
            .toolbar(removing: namesItself && !isOff ? .title : nil)
            .modifier(BarSearchField(search: isOff ? nil : search))
    }
}

private struct BarSearchField: ViewModifier {
    var search: BarSearch?
    @FocusState private var isTyped: Bool

    func body(content: Content) -> some View {
        if let search {
            content
                .searchable(text: search.text, placement: .toolbar, prompt: search.prompt)
                .searchFocused($isTyped)
                // No second one beside it
                .preference(key: MacHasField.self, value: true)
                .onSubmit(of: .search, search.submit)
                .focusedSceneValue(\.macFind, MacAction { isTyped = true })
                .task(id: MacFind.shared.isWanted) {
                    // Only the search page's own field: another page's is for looking through that page
                    guard MacFind.shared.isWanted, search.leads else { return }
                    try? await Task.sleep(for: .milliseconds(300))
                    (isTyped, MacFind.shared.isWanted) = (true, false)
                }
        } else {
            content
        }
    }
}

extension ToolbarContent {
    /// Words in the bar aren't a button: no glass around them.
    @ToolbarContentBuilder func bare() -> some ToolbarContent {
        if #available(macOS 26.0, *) { sharedBackgroundVisibility(.hidden) } else { self }
    }
}

/// Takes what's free in a window's bar, so that what comes after stands at its right.
@MainActor @ToolbarContentBuilder func pushApart() -> some ToolbarContent {
    if #available(macOS 26.0, *) { ToolbarSpacer(.flexible) } else { ToolbarItem { Spacer() } }
}
