import SwiftUI

extension View {
    /// How the pages' buttons, fields, menus and forms look here. A sheet is told again: not all of it comes along
    /// to one by itself.
    func looksOfAMac() -> some View {
        // A Mac puts a grey bezel on a button that asks for no look of its own; the pages mean none
        buttonStyle(.borderless)
            // The same for a field: the pages draw their own wells
            .textFieldStyle(.plain)
            // A menu shows the label the page gave it, all of it, and no arrow of the Mac's beside it
            .menuStyle(.button)
            .menuIndicator(.hidden)
            // And a form in groups, as everywhere else in the app: a Mac would set it out in two columns of words
            .formStyle(.grouped)
    }
}

/// A field without its title standing beside it, as on the iPhone, where the title is what an empty field says. The
/// pages name their fields above them. Shadows SwiftUI's own, so the pages stay as they are.
struct TextField: View {
    private var field: AnyView

    init(_ title: String, text: Binding<String>, prompt: Text? = nil, axis: Axis = .horizontal) {
        field = AnyView(SwiftUI.TextField(title, text: text, prompt: prompt ?? Text(title), axis: axis).labelsHidden())
    }

    init(_ title: String, text: Binding<String>, selection: Binding<TextSelection?>, prompt: Text? = nil) {
        field = AnyView(SwiftUI.TextField(title, text: text, selection: selection, prompt: prompt ?? Text(title)).labelsHidden())
    }

    var body: some View { field }
}

struct SecureField: View {
    private var field: AnyView

    init(_ title: String, text: Binding<String>, prompt: Text? = nil) {
        field = AnyView(SwiftUI.SecureField(title, text: text, prompt: prompt ?? Text(title)).labelsHidden())
    }

    var body: some View { field }
}
