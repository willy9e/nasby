import SwiftUI

// iOS's "Button Shapes" (Settings, Accessibility, Display & Text Size) draws a big capsule behind every button that has no style
// of its own. Rows, menus and the bar have no room for that. Everything here but `wholeRow` does nothing while the setting is off.

/// A list's rows that do something, without the capsule: iOS underlines their words instead, as it does for any plain button.
/// A button with a style of its own keeps it.
struct RowShapes: ViewModifier {
    @Environment(\.accessibilityShowButtonShapes) private var isShaped

    func body(content: Content) -> some View {
        if isShaped { content.buttonStyle(RowButton()) } else { content }
    }
}

private struct RowButton: PrimitiveButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        Button(role: configuration.role, action: configuration.trigger) {
            // As far as the row goes, however short the words are: the row cuts off what's past its edges. The same is taken
            // back round the button, so nothing moves for it
            configuration.label.padding(.horizontal, Self.wide).padding(.vertical, Self.high).contentShape(Rectangle())
        }
        // Underlines the words, keeps the accent, the red of a destructive one and the dimming, and dims while it's pressed
        .buttonStyle(.borderless)
        .padding(.horizontal, -Self.wide)
        .padding(.vertical, -Self.high)
    }

    private static let wide: CGFloat = 1000
    /// A row's own margin above and below
    private static let high: CGFloat = 11
}

extension View {
    /// For a button that's a row by itself: it reacts as far as the row goes, and not only on its words. iOS's lists do that by
    /// themselves, but not for rows that were taken apart for the columns (`CardForm`, `CardList`).
    func wholeRow() -> some View { buttonStyle(RowButton()) }

    /// For a menu on a page, whose label is a chip, a mark or a few words. iOS would draw its capsule round all of the finger's room,
    /// over what stands beside it. A chip has a shape of its own; bare words (`isWords`) are underlined instead.
    func ownShape(isWords: Bool = false) -> some View { modifier(OwnShape(isWords: isWords)) }
}

private struct OwnShape: ViewModifier {
    var isWords: Bool
    @Environment(\.accessibilityShowButtonShapes) private var isShaped

    func body(content: Content) -> some View {
        if !isShaped { content } else if isWords { content.buttonStyle(.borderless) } else { content.buttonStyle(.plain) }
    }
}

/// A word to tap in the bar at the top. Under Button Shapes iOS squeezes its pill into a small circle round an underlined word:
/// this gives it the room it has otherwise.
struct BarWord: View {
    var title: String
    @Environment(\.accessibilityShowButtonShapes) private var isShaped

    init(_ title: String) { self.title = title }

    var body: some View {
        if isShaped { Text(title).padding(.horizontal, 12) } else { Text(title) }
    }
}

/// A button that is such a word.
struct BarButton: View {
    var title: String
    var role: ButtonRole?
    var action: () -> Void

    init(_ title: String, role: ButtonRole? = nil, action: @escaping () -> Void) {
        (self.title, self.role, self.action) = (title, role, action)
    }

    var body: some View {
        Button(role: role, action: action) { BarWord(title) }
    }
}
