import SwiftUI

/// The Settings window (⌘,): the iPhone's Settings page in the Mac's tabs. Before anyone is signed in there's
/// only what's kept on this Mac, and the NAS's own settings are a tab for whoever runs it.
struct MacSettings: View {
    @Environment(Session.self) private var session
    @Bindable private var window = MacSettingsWindow.shared

    private var isSignedIn: Bool { session.phase == .signedIn }

    var body: some View {
        TabView(selection: $window.tab) {
            Tab("General", systemImage: "gearshape", value: MacSettingsWindow.Page.general) {
                page { SettingsView(part: isSignedIn ? .general : .signedOut) }
            }
            if isSignedIn {
                Tab("Account", systemImage: "person.crop.circle", value: MacSettingsWindow.Page.account) {
                    page { SettingsView(part: .account) }
                }
                Tab("Options", systemImage: "slider.horizontal.3", value: MacSettingsWindow.Page.options) {
                    page { SettingsView(part: .options) }
                }
                if session.config?.me.runsIt == true {
                    Tab("NAS", systemImage: "server.rack", value: MacSettingsWindow.Page.nas) { page { NASSettingsView() } }
                }
            }
        }
        .environment(\.horizontalSizeClass, .regular)
        .environment(\.verticalSizeClass, .regular)
        .frame(minWidth: 620, idealWidth: 720, maxWidth: .infinity, minHeight: 440, idealHeight: 560, maxHeight: .infinity)
    }

    private func page<Content: View>(@ViewBuilder _ content: @escaping () -> Content) -> some View {
        // A page's way further in starts over when somebody else signs in
        TabPages { content() }.id(isSignedIn)
    }
}

/// Which tab the window shows, for what leads to a certain one.
@MainActor @Observable
final class MacSettingsWindow {
    enum Page: String { case general, account, options, nas }

    static let shared = MacSettingsWindow()
    var tab = Page.general
}

/// Where a page leads to Settings: the window opens, and the page it led from is there again.
struct MacSettingsLink: View {
    @Environment(\.openSettings) private var openSettings
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        Theme.bg.ignoresSafeArea().onAppear {
            MacSettingsWindow.shared.tab = .account
            openSettings()
            dismiss()
        }
    }
}
