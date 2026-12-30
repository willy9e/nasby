import CryptoKit
import SwiftUI
import UserNotifications

/// Notifications on this iPhone: whether they're wanted, iOS's say in it, the device the NAS has for
/// this sign-in, and where a tap on one leads. One for the whole app.
@MainActor @Observable
final class Pushes {
    static let shared = Pushes()

    /// What's asked of iOS. The tests answer for it.
    struct System {
        #if os(iOS)
        var status: @MainActor () async -> UNAuthorizationStatus = { await Pushes.authorization() }
        var ask: @MainActor () async -> Void = {
            // The UI tests start over with "-reset", and iOS's question would stand in their way
            guard !ProcessInfo.processInfo.arguments.contains("-reset") else { return }
            _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
        }
        var register: @MainActor () -> Void = { UIApplication.shared.registerForRemoteNotifications() }
        var unregister: @MainActor () -> Void = { UIApplication.shared.unregisterForRemoteNotifications() }
        /// Takes away what still lies on the lock screen and in Notification Center.
        var clear: @MainActor () -> Void = { UNUserNotificationCenter.current().removeAllDeliveredNotifications() }
        #else
        // A Mac gets no push notifications yet: nothing is asked of macOS
        var status: @MainActor () async -> UNAuthorizationStatus = { .notDetermined }
        var ask: @MainActor () async -> Void = {}
        var register: @MainActor () -> Void = {}
        var unregister: @MainActor () -> Void = {}
        var clear: @MainActor () -> Void = {}
        #endif
    }

    nonisolated static func authorization() async -> UNAuthorizationStatus {
        await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
    }

    private static let offKey = "push.off", idKey = "push.id", markKey = "push.mark"

    private let defaults: UserDefaults
    private let keychain: Keychain
    private let system: System
    @ObservationIgnored private weak var session: Session?
    /// Apple's address for this app on this iPhone, in hex, once iOS has said it.
    @ObservationIgnored private var token: String?
    @ObservationIgnored private var sending = false

    /// Switched off on this iPhone. That stays through sign-outs and starts.
    private(set) var isOff: Bool
    private(set) var status = UNAuthorizationStatus.notDetermined
    /// The NAS's number for this iPhone.
    private(set) var deviceID: Int?
    /// Why this iPhone couldn't be set up.
    private(set) var trouble: String?
    /// Goes up when the NAS has taken or dropped this iPhone, so the list of devices is read again.
    private(set) var changes = 0
    /// Where a tapped notification leads, until there's a page to lead there from.
    private(set) var pending: Tapped?

    init(defaults: UserDefaults = .standard, keychain: Keychain = Push.keychain(), system: System = System()) {
        (self.defaults, self.keychain, self.system) = (defaults, keychain, system)
        isOff = defaults.bool(forKey: Self.offKey)
        deviceID = defaults.object(forKey: Self.idKey) as? Int
    }

    private var isDenied: Bool { status == .denied }
    #if os(iOS)
    private var isAllowed: Bool { [.authorized, .provisional, .ephemeral].contains(status) }
    #else
    private var isAllowed: Bool { [.authorized, .provisional].contains(status) }        // an App Clip's "ephemeral" isn't a Mac's
    #endif

    /// The NAS, when somebody is signed in to one that sends notifications. An older one is never asked.
    private func client(of session: Session) -> NasbyClient? {
        guard session.phase == .signedIn, session.config?.push == true, let client = session.client, client.token != nil else { return nil }
        return client
    }

    /// Somebody is in, or the app came to the front: iOS is asked once, and this iPhone is given to the NAS.
    func follow(_ session: Session) async {
        guard client(of: session) != nil else { return }
        self.session = session
        status = await system.status()
        guard !isOff else {
            _ = await drop(session)
            return
        }
        if status == .notDetermined {
            await system.ask()
            status = await system.status()
        }
        guard !isOff, isAllowed else { return }
        system.register()           // the answer comes to `received`
        await send()
    }

    func received(_ data: Data) async {
        token = data.map { String(format: "%02x", $0) }.joined()
        await send()
    }

    func failed(_ error: Error) { trouble = "iOS couldn't set this \(ThisDevice.name) up for notifications: \(error.localizedDescription)" }

    /// The session has another token (the owner's password changed): the NAS dropped the device with the old one.
    func renewed() async { await send() }

    /// Gives this iPhone to the NAS, unless it has it already for this very sign-in and address of Apple's.
    private func send() async {
        guard !isOff, !sending, let token, let session, let client = client(of: session), let secret = client.token else { return }
        let mark = Self.mark(token, secret)
        guard deviceID == nil || defaults.string(forKey: Self.markKey) != mark else { return }
        sending = true
        #if DEBUG
        let env = "sandbox"
        #else
        let env = "production"
        #endif
        do {
            let id = try await client.registerPush(token: token, key: Push.key(in: keychain), env: env)
            // Switched off or signed out while the NAS took its time
            if !isOff, session.client === client, client.token == secret {
                let old = deviceID
                keep(id, mark: mark)
                trouble = nil
                // Apple gave another address: what the NAS had under the last one would get every alert a second time
                if let old, old != id { try? await client.removePush(old) }
            } else {
                try? await client.removePush(id)
            }
        } catch {
            trouble = error.localizedDescription
        }
        sending = false
        // Apple said another address while this one was on its way
        if self.token != token { await send() }
    }

    private static func mark(_ token: String, _ secret: String) -> String {
        SHA256.hash(data: Data("\(token) \(secret)".utf8)).map { String(format: "%02x", $0) }.joined()
    }

    private func keep(_ id: Int?, mark: String?) {
        deviceID = id
        defaults.set(id, forKey: Self.idKey)
        defaults.set(mark, forKey: Self.markKey)
        changes += 1
    }

    /// The switch on. Also for an iPhone that was taken off the list from somewhere else.
    func turnOn(_ session: Session) async {
        isOff = false
        defaults.set(false, forKey: Self.offKey)
        trouble = nil
        defaults.removeObject(forKey: Self.markKey)        // given to the NAS again, whatever it was told before
        await follow(session)
    }

    /// The switch off. iOS stops delivering at once; the NAS is told, now or the next time it answers.
    /// Returns what to say when it couldn't be told.
    func turnOff(_ session: Session) async -> String? {
        isOff = true
        defaults.set(true, forKey: Self.offKey)
        system.unregister()
        token = nil             // iOS says it anew when this is switched on, and it may be another one
        self.session = session
        return await drop(session).map { "This \(ThisDevice.name) won't get notifications any more. Your NAS still lists it: \($0)" }
    }

    private func drop(_ session: Session) async -> String? {
        guard let id = deviceID, let client = client(of: session) else { return nil }
        do {
            try await client.removePush(id)
            keep(nil, mark: nil)
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    /// Signed out, or the session ended: the key goes, iOS stops delivering, and what has arrived goes too, as it shows this account's words.
    /// The NAS ends the device with the session.
    func forget() {
        system.clear()
        Push.forgetKey(in: keychain)
        if token != nil || deviceID != nil { system.unregister() }
        keep(nil, mark: nil)
        (session, trouble, pending, token) = (nil, nil, nil, nil)
    }

    /// A notification was tapped. What it names is only data: see `Route.from(path:)`.
    func tapped(_ path: String) { pending = Route.from(path: path) }

    func take() -> Tapped? {
        defer { pending = nil }
        return pending
    }
}

/// Where a tapped notification leads.
enum Tapped: Equatable, Sendable {
    /// One page of the NAS's settings, by the web's name for it.
    case setting(String)
    /// A file, which the NAS is asked about first.
    case item(Int)
    /// The web app's own page.
    case web(route: String, title: String)
}

extension Route {
    /// The page for the path a notification came with: the web app's address after "#". Nil for none, and for
    /// anything that doesn't look like one of those.
    nonisolated static func from(path: String) -> Tapped? {
        let allowed = Set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.~/?=&%+,:")
        guard path.hasPrefix("#/"), path.utf8.count <= 1000 else { return nil }
        let rest = String(path.dropFirst(2))
        guard let first = rest.first, first.isLetter, rest.allSatisfy(allowed.contains), !rest.contains("..") else { return nil }
        let parts = rest.split(separator: "?", maxSplits: 1).map(String.init)
        let page = parts[0].split(separator: "/").map(String.init)
        if parts.count == 1, page.count == 2, page[0] == "settings", page[1].allSatisfy({ $0.isLowercase || $0.isNumber }) {
            return .setting(page[1])
        }
        if parts[0] == "search", parts.count == 2, parts[1].hasPrefix("open=") {
            let number = parts[1].dropFirst("open=".count)
            guard number.allSatisfy(\.isNumber), let id = Int(number) else { return nil }
            return .item(id)
        }
        guard let name = page.first else { return nil }
        return .web(route: rest, title: name.prefix(1).uppercased() + name.dropFirst())
    }
}

// MARK: - What iOS tells the app

#if os(iOS)
extension AppDelegate: UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        Task { await Pushes.shared.received(deviceToken) }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        Pushes.shared.failed(error)
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                            withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) {
        done([.banner, .list, .sound])
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                            withCompletionHandler done: @escaping () -> Void) {
        if response.actionIdentifier == UNNotificationDefaultActionIdentifier,
           let path = response.notification.request.content.userInfo["path"] as? String {
            Task { @MainActor in Pushes.shared.tapped(path) }
        }
        done()
    }
}
#endif
