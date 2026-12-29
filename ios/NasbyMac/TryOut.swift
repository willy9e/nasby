#if DEBUG
import SwiftUI

/// Opens the app somewhere without a hand on it, to see how it looks or to try something. Only in a debug build,
/// and everything is given as `-name value`: a bare word is taken for a file to open, and then no window comes.
///
///     -try 1                 a sign-in of its own, apart from the app's, forgotten when it quits (another word keeps it)
///     -address http://…      connects and signs in, with NASBY_TRY_PASSWORD and NASBY_TRY_NAME from the environment
///     -look dark             light or dark
///     -size 1180x760         the window's size
///     -picture 6             after so many seconds, writes the window into window.png, says where, and quits
@MainActor
enum TryOut {
    private static func word(_ name: String) -> String? { UserDefaults.standard.string(forKey: name) }
    private static let name = word("try")
    /// The sign-in's own places: settings, and Keychain entries. Never the app's.
    private static var service: String { "app.nasby.try.\(name == "1" ? String(getpid()) : name ?? "")" }

    static func session() -> Session? {
        guard name != nil else { return nil }
        guard let own = UserDefaults(suiteName: service) else { return nil }
        return Session(defaults: own, keychain: Keychain(service: service), store: SharedStore(name: service + ".shared"))
    }

    static func run(_ session: Session) async {
        guard name != nil else { return }
        let look = Theme.shared.mode
        if let mode = word("look").flatMap(Theme.Mode.init(rawValue:)) { Theme.shared.mode = mode }
        let window = NSApplication.shared.windows.first { $0.isVisible }
        let sides = word("size")?.split(separator: "x").compactMap { Double($0) } ?? []
        if sides.count == 2 { window?.setContentSize(NSSize(width: sides[0], height: sides[1])) }
        if let address = word("address"), session.phase != .signedIn {
            do {
                try await session.connect(to: address)
                let environment = ProcessInfo.processInfo.environment
                if let password = environment["NASBY_TRY_PASSWORD"] {
                    try await session.signIn(password: password, name: environment["NASBY_TRY_NAME"], code: nil)
                }
            } catch {
                print("TryOut: \(error.localizedDescription)")
            }
        }
        say("TryOut: \(session.phase), \(session.config?.me.owner == true ? "owner" : "not the owner")")
        guard let seconds = word("picture").flatMap(Double.init) else { return }
        try? await Task.sleep(for: .seconds(seconds))
        picture(of: window)
        Theme.shared.mode = look
        forget()
        NSApplication.shared.terminate(nil)
    }

    private static func say(_ words: String) {
        print(words)
        fflush(stdout)
    }

    /// The app draws its own window: what's behind glass, and video, stay blank in it.
    private static func picture(of window: NSWindow?) {
        guard let view = window?.contentView?.superview ?? window?.contentView,
              let drawn = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return say("TryOut: no window") }
        view.cacheDisplay(in: view.bounds, to: drawn)
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("window.png")
        do {
            try drawn.representation(using: .png, properties: [:])?.write(to: file)
            say("TryOut: picture at \(file.path)")
        } catch {
            say("TryOut: \(error.localizedDescription)")
        }
    }

    /// The one-time sign-in leaves nothing behind.
    private static func forget() {
        guard name == "1" else { return }
        let keys = Keychain(service: service), shared = Keychain(service: service + ".shared")
        keys.set(nil, for: Session.tokenKey)
        for key in ["account.token", "send.key"] { shared.set(nil, for: key) }
        for suite in [service, service + ".shared"] { UserDefaults.standard.removePersistentDomain(forName: suite) }
    }
}
#endif
