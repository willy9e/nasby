import Foundation

/// What the app leaves for its extensions: which NAS, and the key for sending files to it.
/// The address is in the app group's settings; the key is in the Keychain under the app group.
struct SharedStore: Sendable {
    static let group: String? = {
        let g = Bundle.main.object(forInfoDictionaryKey: "NasbyAppGroup") as? String
        return g?.isEmpty == false ? g : nil
    }()

    /// Settings both the app and its extensions can read.
    static var settings: UserDefaults { group.flatMap(UserDefaults.init(suiteName:)) ?? .standard }
    /// Whether this runs in another app's sheet or in Files, and not as the app itself.
    static let isExtension = Bundle.main.bundleURL.pathExtension == "appex"

    /// The tests' own, apart from what the app they run in has.
    var name: String?
    private var defaults: UserDefaults { name.flatMap(UserDefaults.init(suiteName:)) ?? Self.settings }
    private var keychain: Keychain { name.map { Keychain(service: $0, group: Self.group) } ?? Keychain(group: Self.group) }

    /// The app's sign-in, for the Files extension: it does everything the app can.
    struct Account: Sendable, Equatable {
        var address: URL
        var token: String
        /// What the account may do. What it may not isn't offered in Files. Who it is isn't kept there.
        let me: Me

        init(address: URL, token: String, me: Me = .assumed(mayEdit: true)) { (self.address, self.token, self.me) = (address, token, me.powers) }
    }

    /// `Account.me` as it's kept. Any of it can be missing: another version of the app may have written it.
    private struct Powers: Codable {
        var role: String?
        var owner, admin: Bool?
        var level: String?
        var rights, folders: [String]?
        var home: String?

        init(_ me: Me) {
            (role, owner, admin, level) = (me.role, me.owner, me.admin, me.level)
            (rights, folders, home) = (me.rights, me.folders, me.home)
        }
    }

    var account: Account? {
        get {
            guard let text = defaults.string(forKey: "account.address"), let url = URL(string: text),
                  let token = keychain.get("account.token") else { return nil }
            var me = Me.assumed(mayEdit: defaults.object(forKey: "account.canEdit") as? Bool ?? true)
            // Not when it's for another sign-in: the app was an earlier version for a while, and that knows only the one above
            if defaults.string(forKey: "account.meFor") == FilesMemory.name(token),
               let kept = defaults.data(forKey: "account.me").flatMap({ try? JSONDecoder().decode(Powers.self, from: $0) }) {
                let role = kept.role ?? me.role
                me = Me(name: "", role: role, owner: kept.owner ?? false, home: kept.home, folders: kept.folders,
                        level: kept.level, rights: kept.rights ?? Me.assumed(mayEdit: role == "editor").rights, admin: kept.admin)
            }
            return Account(address: url, token: token, me: me)
        }
        nonmutating set {
            keychain.set(newValue?.token, for: "account.token")
            defaults.set(newValue?.address.absoluteString, forKey: "account.address")
            let me = newValue?.me
            defaults.set(me.flatMap { try? JSONEncoder().encode(Powers($0)) }, forKey: "account.me")
            defaults.set(newValue.map { FilesMemory.name($0.token) }, forKey: "account.meFor")
            // For an earlier version, should somebody go back to it. It has one yes or no for all of these, everywhere
            defaults.set(me.map { [Right.add, .organize, .delete].allSatisfy($0.mayEverywhere) }, forKey: "account.canEdit")
        }
    }

    /// A folder both the app and its extensions can write in.
    static var container: URL {
        if let shared = group.flatMap({ FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: $0) }) { return shared }
        #if os(macOS)
        // macOS empties Caches when the disk fills, and what's kept here must stay
        let own = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Nasby", isDirectory: true)
        try? FileManager.default.createDirectory(at: own, withIntermediateDirectories: true)
        return own
        #else
        return FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
        #endif
    }

    /// The key this device sends with, and where its files land.
    struct Sending: Sendable, Equatable {
        var address: URL
        var key: String
        var keyID: Int
        var folder: String
        /// The account the key was made for (`Session.account`): the NAS files what's sent with it
        /// as that account's. Nil for a key from before this was noted.
        var whose: String?
    }

    var sending: Sending? {
        get {
            let d = defaults
            guard let text = d.string(forKey: "send.address"), let url = URL(string: text),
                  let key = keychain.get("send.key"), let folder = d.string(forKey: "send.folder") else { return nil }
            return Sending(address: url, key: key, keyID: d.integer(forKey: "send.id"), folder: folder, whose: d.string(forKey: "send.whose"))
        }
        nonmutating set {
            let d = defaults
            keychain.set(newValue?.key, for: "send.key")
            if let v = newValue {
                d.set(v.address.absoluteString, forKey: "send.address")
                d.set(v.keyID, forKey: "send.id")
                d.set(v.folder, forKey: "send.folder")
                d.set(v.whose, forKey: "send.whose")
            } else {
                for k in ["send.address", "send.id", "send.folder", "send.whose"] { d.removeObject(forKey: k) }
            }
        }
    }
}

extension Me {
    /// What the app goes by until the NAS has said who this is: somebody who may do it all, or only look.
    static func assumed(mayEdit: Bool) -> Me {
        let rights: [Right] = mayEdit ? Right.allCases : [.ask, .addons]
        return Me(name: "", role: mayEdit ? "editor" : "viewer", owner: false, rights: rights.map(\.rawValue))
    }

    /// What the account may do, without who it is.
    var powers: Me { Me(name: "", role: role, owner: owner, home: home, folders: folders, level: level, rights: rights, admin: admin) }
}
