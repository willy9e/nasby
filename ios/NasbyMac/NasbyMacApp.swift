import SwiftUI

@main
struct NasbyMacApp: App {
    @NSApplicationDelegateAdaptor(MacDelegate.self) private var delegate
    @State private var session: Session
    /// When the app was last in front.
    @State private var leftAt = Date.now
    private static let began = Date.now

    init() {
        #if DEBUG
        _session = State(initialValue: TryOut.session() ?? Session())
        #else
        _session = State(initialValue: Session())
        #endif
    }

    var body: some Scene {
        // One window: how wide a page is, and the like, is kept once for the app
        Window("Nasby", id: "main") {
            RootView()
                .modifier(SignedOutSettings())
                .looksOfAMac()
                .environment(session)
                .themed()
                .writesItsWay()
                .frame(minWidth: 760, minHeight: 480)
                .task {
                    // The app may have been closed over an open file from a locked folder, or over
                    // something on its way to the NAS
                    FilesExtra.forgetLockedCopies()
                    let began = Self.began
                    Task.detached(priority: .utility) { Leftovers.sweep(before: began) }
                    await session.start()
                    #if DEBUG
                    await TryOut.run(session)
                    #endif
                }
                .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
                    FilesApp.refresh()
                    let isOld = Date.now.timeIntervalSince(leftAt) > 300
                    Task { await session.comeToFront(isOld: isOld) }
                }
                .onReceive(NotificationCenter.default.publisher(for: NSApplication.didResignActiveNotification)) { _ in leftAt = .now }
                // Midnight, on a Mac that's left open: what's due today is another thing now
                .onReceive(NotificationCenter.default.publisher(for: .NSCalendarDayChanged).receive(on: RunLoop.main)) { _ in
                    if NSApplication.shared.isActive { session.lookAfresh() }
                }
        }
        .defaultSize(width: 1180, height: 760)
        .windowToolbarStyle(.unified)
        .commands { MacCommands() }
    }
}

/// Settings before anyone is signed in: what's kept on this Mac, in a sheet. Signed in they're a page of the window.
private struct SignedOutSettings: ViewModifier {
    @Environment(Session.self) private var session
    @Bindable private var place = MacSettingsPlace.shared

    func body(content: Content) -> some View {
        content.sheet(isPresented: $place.isOut) {
            TabPages {
                SettingsView(part: .signedOut)
                    .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { place.isOut = false } } }
            }
            .frame(width: 520, height: 420)
        }
        .onChange(of: session.phase) { _, now in if now == .signedIn { place.isOut = false } }
    }
}

/// What a Mac asks an app as a whole.
final class MacDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        ExactWords.shared.begin()
    }

    /// With its window closed the app goes on while music plays or something is sent.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        !(MusicPlayer.shared.isPlaying || Uploads.shared.busy)
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard Uploads.shared.busy else { return .terminateNow }
        let alert = NSAlert()
        alert.messageText = "Nasby is still sending files. Quit anyway?"
        alert.informativeText = "Scans are kept until they're sent. Other files that haven't left this Mac have to be picked again."
        alert.addButton(withTitle: "Keep sending")
        alert.addButton(withTitle: "Quit")
        return alert.runModal() == .alertSecondButtonReturn ? .terminateNow : .terminateCancel
    }
}
