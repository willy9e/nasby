import SwiftUI

/// The keys over a picture: the arrows go to the one before and after, Escape closes.
struct MacViewerKeys: ViewModifier {
    var step: (Int) -> Void
    var close: () -> Void
    @FocusState private var hasKeys: Bool

    func body(content: Content) -> some View {
        content
            .focusable()
            .focusEffectDisabled()
            .focused($hasKeys)
            .onKeyPress(.leftArrow) { step(-1); return .handled }
            .onKeyPress(.rightArrow) { step(1); return .handled }
            .onKeyPress(.escape) { close(); return .handled }
            .onExitCommand(perform: close)
            .task { hasKeys = true }
    }
}
